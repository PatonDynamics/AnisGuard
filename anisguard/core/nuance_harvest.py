"""Toggleable harvested nuance primitives & shadow-ready sequential workflow predictor.

Pure-stdlib, zero-legacy-dependency module implementing four independently
toggleable capabilities harvested from AnisGuard's Capability Archaeology audit:

1. Explicit User Intent & Negation Polarity (``ANISGUARD_INTENT_POLARITY``):
   Explicit authority cues (explain/inspect/propose/execute) outrank learned
   priors, and explicitly negated targets ("do not touch billing") are stripped
   from retrieval queries and guarded against positive PDGD pollution.
2. Cross-Layer Architectural Community Packing (``ANISGUARD_CROSS_LAYER_PACK``):
   Groups 1-hop AST neighbors by architectural area so connected cross-layer
   files surface instead of one folder monopolizing every neighbor slot.
3. Active Reviewed Negative Invariants (``ANISGUARD_NEGATIVE_INVARIANTS``):
   Surfaces matching repo-owned "NEVER / DO NOT / AVOID" Core Memory rules
   on Turn 2+ only when the prompt shares concrete domain overlap.
4. Shadow-Ready Sequential Workflow Predictor (``ANISGUARD_SEQUENTIAL_PREDICTOR``):
   Combines variable-order Markov suffix smoothing (TemporalDirichlet) with
   2-step discounted SuccessorModel occupancy over real edit/read sequences.
   Defaults to ``shadow`` mode: records transitions and tracks live Top-3
   shadow hit-rate automatically with zero prompt bytes until toggled ``on``.
"""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"0", "false", "no", "off"}
_VALID_SEQ_MODES = {"off", "shadow", "on"}

_SEQ_STATE_REL = Path(".agents") / "working" / "sequential-workflow-v1.json"
_CORE_MEMORY_REL = Path(".agents") / "memory" / "core_memory.md"
_INACTIVE_STATUS_RE = re.compile(
    r"^\s*[-*]?\s*(?:status|temporal[-_ ]status)\s*:\s*"
    r"(?:rejected|superseded|expired|inactive|contradicted|deprecated)\b",
    re.IGNORECASE,
)
_SUPERSEDED_BY_RE = re.compile(
    r"^\s*[-*]?\s*superseded[-_ ]by\s*:\s*\S+",
    re.IGNORECASE,
)

_STOP_WORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "only",
        "just",
        "file",
        "files",
        "code",
        "repo",
        "make",
        "made",
        "changes",
        "change",
        "anything",
        "nothing",
        "yet",
        "now",
        "here",
        "there",
        "about",
        "please",
        "need",
        "want",
        "should",
        "would",
        "could",
        "right",
        "still",
        "also",
        "leave",
        "touch",
        "edit",
        "modify",
        "delete",
        "remove",
        "update",
        "check",
        "inspect",
        "explain",
        "without",
        "instead",
        "before",
        "after",
        "other",
        "existing",
        "current",
        "them",
        "their",
        "they",
        "your",
        "ours",
        "been",
        "being",
        "have",
        "will",
    }
)

_EXPLAIN_RE = re.compile(
    r"\b(?:just\s+explain|only\s+explain|let'?s\s+(?:just\s+)?(?:talk|discuss)|"
    r"don'?t\s+make\s+any\s+changes|do\s+not\s+make\s+any\s+changes|"
    r"no\s+code\s+changes|discussion\s+only)\b",
    re.IGNORECASE,
)
_INSPECT_RE = re.compile(
    r"\b(?:only\s+inspect|inspect\s+only|read[- ]only|audit\s+without\s+edit\w*|"
    r"do\s+not\s+edit|don'?t\s+edit\s+anything|don'?t\s+change\s+any\s+files)\b",
    re.IGNORECASE,
)
_PROPOSE_RE = re.compile(
    r"\b(?:don'?t\s+carry\s+(?:any\s+)?out|do\s+not\s+carry\s+out|"
    r"just\s+(?:give|propose|suggest)\s+(?:me\s+)?(?:some\s+)?options|"
    r"plan\s+only|propose\s+only)\b",
    re.IGNORECASE,
)
_EXECUTE_RE = re.compile(
    r"\b(?:implement|refactor|apply\s+the\s+fix|fix\s+[a-z0-9_.-]+|wire\s+up|"
    r"go\s+ahead|write\s+the\s+code)\b",
    re.IGNORECASE,
)
_THOROUGH_RE = re.compile(
    r"\b(?:thorough(?:ly)?|comprehensive\s+audit|full\s+audit|deep\s+dive|"
    r"wide\s+sweep)\b",
    re.IGNORECASE,
)
_BRIEF_RE = re.compile(
    r"\b(?:brief(?:ly)?|short\s+summary|tl;dr|quick\s+check)\b",
    re.IGNORECASE,
)

_NEGATED_CLAUSE_RE = re.compile(
    r"(?i)\b(?:do\s+not|don'?t|never|without|avoid|leave|ignore|exclude)\s+"
    r"(?P<verb>(?:touch(?:ing)?|edit(?:ing)?|modify(?:ing)?|chang(?:e|ing)|"
    r"delet(?:e|ing)|updat(?:e|ing)|mix(?:ing)?|break(?:ing)?|refactor(?:ing)?|"
    r"pollut(?:e|ing)|includ(?:e|ing))\b\s*)?"
    r"(?P<determiner>(?:the|my|our|your|any|this|that|these|those)\s+)?"
    r"(?P<targets>[`'\"]?[A-Za-z0-9_./:-]{2,64}[`'\"]?"
    r"(?:\s+(?:or|and)\s+(?!(?:do|don'?t|never|without|avoid|leave|ignore|exclude)\b)"
    r"[`'\"]?[A-Za-z0-9_./:-]{2,64}[`'\"]?)?)"
    r"(?P<folder>\s+(?:folder|directory)\b)?"
)
_NAMED_FILE_RE = re.compile(
    r"^`[^`]+`$|[/\\_]|[a-z][A-Z]|^\.[A-Za-z][\w-]+$|\w\.(?:py|tsx?|jsx?|[cm]js|cc?|h|"
    r"[ch]pp|rs|go|java|cs|json|ya?ml|toml|md|txt|sh|ps1|css|html|sql|desktop)$"
)

_INVARIANT_LINE_RE = re.compile(
    r"(?i)(?:(?<![A-Za-z0-9_])(?:NEVER|DO\s+NOT|MUST\s+NOT|AVOID|FORBIDDEN\s*:)\b|\[NEGATIVE\s+CONSTRAINT\])"
)
_DOMAIN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_./-]{2,48}")
_BACKTICK_TOKEN_RE = re.compile(r"`([^`\n]{2,64})`")
_FILE_REF_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\."
    r"(?:py|ts|tsx|js|jsx|mjs|cjs|cpp|hpp|c|h|ps1|sh|json|md|go|rs|sql|yaml|yml|toml|css|html))\b",
    re.IGNORECASE,
)


def _as_repo_path(repo: Path | str | None) -> Path | None:
    if repo is None:
        return None
    return repo if isinstance(repo, Path) else Path(repo)


def _is_read_only_env() -> bool:
    for var in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY"):
        if os.environ.get(var, "").strip().lower() in _TRUTHY:
            return True
    return False


def _read_shield_toggle(
    repo: Path | str | None,
    key: str,
    *,
    cfg_obj: dict[str, Any] | None = None,
) -> Any:
    raw = cfg_obj if isinstance(cfg_obj, dict) else None
    if raw is None:
        repo_path = _as_repo_path(repo)
        if repo_path is None:
            return None
        cfg_path = repo_path / ".agents" / "shield_config.json"
        if not cfg_path.is_file() or cfg_path.is_symlink():
            return None
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            # silent-fallback-allow: malformed or unreadable optional shield_config.json
            return None
        raw = loaded if isinstance(loaded, dict) else None
    if not isinstance(raw, dict):
        return None
    nested = raw.get("nuance_harvest")
    if isinstance(nested, dict) and key in nested:
        return nested[key]
    return raw.get(key)


def _resolve_bool_toggle(
    env_var: str,
    config_key: str,
    *,
    repo: Path | None = None,
    explicit: bool | None = None,
    default: bool = True,
    cfg_obj: dict[str, Any] | None = None,
) -> bool:
    if explicit is not None:
        return bool(explicit)
    env_val = os.environ.get(env_var, "").strip().lower()
    if env_val in _TRUTHY:
        return True
    if env_val in _FALSY:
        return False
    cfg_val = _read_shield_toggle(repo, config_key, cfg_obj=cfg_obj)
    if isinstance(cfg_val, bool):
        return cfg_val
    if isinstance(cfg_val, str):
        norm = cfg_val.strip().lower()
        if norm in _TRUTHY:
            return True
        if norm in _FALSY:
            return False
    return default


def resolve_sequential_mode(
    repo: Path | None = None,
    *,
    explicit: str | None = None,
    cfg_obj: dict[str, Any] | None = None,
) -> str:
    """Resolve sequential workflow predictor mode: 'off', 'shadow' (default), or 'on'."""
    for candidate in (
        explicit,
        os.environ.get("ANISGUARD_SEQUENTIAL_PREDICTOR", ""),
        _read_shield_toggle(repo, "sequential_predictor", cfg_obj=cfg_obj),
    ):
        if isinstance(candidate, str):
            norm = candidate.strip().lower()
            if norm in _VALID_SEQ_MODES:
                return norm
    return "shadow"


def get_nuance_toggle_states(
    repo: Path | None = None, *, cfg_obj: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Return effective toggle state for every harvested nuance capability."""
    return {
        "intent_polarity": _resolve_bool_toggle(
            "ANISGUARD_INTENT_POLARITY",
            "intent_polarity",
            repo=repo,
            default=True,
            cfg_obj=cfg_obj,
        ),
        "cross_layer_pack": _resolve_bool_toggle(
            "ANISGUARD_CROSS_LAYER_PACK",
            "cross_layer_pack",
            repo=repo,
            default=True,
            cfg_obj=cfg_obj,
        ),
        "negative_invariants": _resolve_bool_toggle(
            "ANISGUARD_NEGATIVE_INVARIANTS",
            "negative_invariants",
            repo=repo,
            default=True,
            cfg_obj=cfg_obj,
        ),
        "sequential_predictor": resolve_sequential_mode(repo, cfg_obj=cfg_obj),
    }


# ---------------------------------------------------------------------------
# 1. Explicit User Intent & Negation Polarity
# ---------------------------------------------------------------------------


# Ordinary English prose verbs, adverbs, and prepositions that commonly follow
# "do not / never / without / avoid" in instructions (e.g. "never write weights",
# "without ever invoking", "do not override") and must NOT be treated as file/module
# targets unless explicitly backticked or containing code/path punctuation.
_NON_TARGET_PROSE_WORDS = frozenset(
    {
        "add",
        "adding",
        "allow",
        "allowing",
        "always",
        "any",
        "auto",
        "block",
        "blocking",
        "break",
        "breaking",
        "call",
        "calling",
        "commit",
        "committing",
        "create",
        "creating",
        "disable",
        "disabling",
        "enable",
        "enabling",
        "ever",
        "fail",
        "failing",
        "force",
        "forcing",
        "get",
        "getting",
        "install",
        "installing",
        "invoke",
        "invoking",
        "keep",
        "keeping",
        "leak",
        "leaking",
        "let",
        "letting",
        "mutate",
        "mutating",
        "never",
        "override",
        "overriding",
        "overwrite",
        "overwriting",
        "per",
        "print",
        "printing",
        "push",
        "pushing",
        "put",
        "putting",
        "read",
        "reading",
        "recommend",
        "recommending",
        "rely",
        "relying",
        "report",
        "reporting",
        "resync",
        "run",
        "running",
        "send",
        "sending",
        "set",
        "setting",
        "show",
        "showing",
        "skip",
        "skipping",
        "spawn",
        "spawning",
        "start",
        "starting",
        "stop",
        "stopping",
        "sync",
        "syncing",
        "trigger",
        "triggering",
        "try",
        "trying",
        "use",
        "using",
        "wait",
        "waiting",
        "wedge",
        "wedging",
        "write",
        "writing",
    }
)


def _is_code_shaped_token(raw: str, cleaned: str) -> bool:
    if raw.startswith("`") and raw.endswith("`"):
        return True
    if any(ch in cleaned for ch in (".", "/", "_", ":", "-")):
        return True
    return bool(re.search(r"[a-z][A-Z]", cleaned))


def _clean_target_token(raw: str) -> str:
    stripped_raw = raw.strip()
    cleaned = stripped_raw.strip("`'\"").strip(".,;:!?()[]{}")
    if len(cleaned) < 2:
        return ""
    low = cleaned.lower()
    if low in _STOP_WORDS or low.isdigit():
        return ""
    if not _is_code_shaped_token(stripped_raw, cleaned):
        if len(cleaned) < 3 or low in _NON_TARGET_PROSE_WORDS:
            return ""
    return cleaned


def _negated_target(raw: str, clause: re.Match[str]) -> str:
    """Return a protected target, or "" when the words are ordinary prose.

    "Don't" usually negates a thought ("I don't think", "I don't know why X
    fails"), so a plain word counts only after a verb such as "touch" or "edit".
    Otherwise the target must look like a file, path or identifier.
    """
    token = _clean_target_token(raw)
    if not token or _NAMED_FILE_RE.search(raw.strip().rstrip(".,;:!?")):
        return token
    if not clause["verb"] or not re.fullmatch(r"[\w-]+", token):
        return ""
    if clause["folder"]:
        return f"{token}/"
    return "" if clause["determiner"] else token


def _extract_negated_targets(prompt: str) -> tuple[list[str], str]:
    targets: list[str] = []
    seen: set[str] = set()
    spans: list[tuple[int, int]] = []
    for match in _NEGATED_CLAUSE_RE.finditer(prompt):
        parts = re.split(r"\s+(?:and|or)\s+", match["targets"], flags=re.IGNORECASE)
        matched_any = False
        for part in parts:
            tok = _negated_target(part, match)
            if not tok:
                continue
            matched_any = True
            key = tok.lower()
            if key not in seen and len(targets) < 8:
                seen.add(key)
                targets.append(tok)
        if matched_any:
            spans.append(match.span())
    if not spans:
        return [], prompt
    pieces: list[str] = []
    cursor = 0
    for start, end in spans:
        pieces.append(prompt[cursor:start])
        cursor = end
    pieces.append(prompt[cursor:])
    stripped = " ".join(" ".join(pieces).split())
    return targets, stripped if len(stripped) >= 4 else prompt


def _resolve_authority(prompt: str) -> str:
    if _EXPLAIN_RE.search(prompt):
        return "explain"
    if _INSPECT_RE.search(prompt):
        return "inspect"
    if _PROPOSE_RE.search(prompt):
        return "propose"
    if _EXECUTE_RE.search(prompt):
        return "execute"
    return "unknown"


def parse_prompt_intent_polarity(
    prompt: str | None,
    *,
    repo: Path | None = None,
    enabled: bool | None = None,
    cfg_obj: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract explicit authority, depth, and negated targets that outrank priors."""
    text = (prompt or "").strip()
    active = _resolve_bool_toggle(
        "ANISGUARD_INTENT_POLARITY",
        "intent_polarity",
        repo=repo,
        explicit=enabled,
        default=True,
        cfg_obj=cfg_obj,
    )
    if not active or not text:
        return {
            "enabled": active,
            "action_authority": "unknown",
            "investigation_depth": "unknown",
            "negated_targets": [],
            "positive_query": text,
            "has_explicit_constraints": False,
        }
    authority = _resolve_authority(text)
    depth = (
        "thorough"
        if _THOROUGH_RE.search(text)
        else ("brief" if _BRIEF_RE.search(text) else "unknown")
    )
    negated, positive_query = _extract_negated_targets(text)
    has_constraints = authority in {"explain", "inspect", "propose"} or bool(negated)
    return {
        "enabled": True,
        "action_authority": authority,
        "investigation_depth": depth,
        "negated_targets": negated,
        "positive_query": positive_query,
        "has_explicit_constraints": has_constraints,
    }


def format_explicit_constraints_section(
    intent: dict[str, Any], *, max_bytes: int = 320
) -> str:
    """Render a compact Turn-2+ constraint note only when explicit constraints exist."""
    if not intent.get("enabled") or not intent.get("has_explicit_constraints"):
        return ""
    bits: list[str] = []
    auth = str(intent.get("action_authority") or "unknown")
    if auth in {"explain", "inspect", "propose"}:
        bits.append(f"authority={auth} (no silent edits)")
    depth = str(intent.get("investigation_depth") or "unknown")
    if depth != "unknown":
        bits.append(f"depth={depth}")
    negated = [str(x) for x in (intent.get("negated_targets") or []) if str(x).strip()]
    if negated:
        bits.append("do_not_touch=" + ", ".join(negated[:5]))
    if not bits:
        return ""
    section = "## Explicit Turn Constraints (outrank learned priors)\n- " + " | ".join(
        bits
    )
    if len(section.encode("utf-8")) > max_bytes:
        section = section.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")
    return section


def filter_negated_paths(paths: list[str], negated_targets: list[str]) -> list[str]:
    """Drop repo-relative paths explicitly negated by the current prompt."""
    if not paths or not negated_targets:
        return list(paths)
    needles = [
        t.lower().lstrip("./")
        for t in negated_targets
        if len(t.strip()) >= 3 or any(ch in t for ch in (".", "/", "_"))
    ]
    if not needles:
        return list(paths)
    kept: list[str] = []
    for path in paths:
        low = path.replace("\\", "/").lower()
        stem = Path(low).stem
        if any(n == low or n == stem or f"/{n}" in f"/{low}" for n in needles):
            continue
        kept.append(path)
    return kept


# ---------------------------------------------------------------------------
# 2. Cross-Layer Architectural Community Packing
# ---------------------------------------------------------------------------


def classify_architectural_area(path: str) -> str:
    """Map a repo-relative path into a coarse architectural layer/community."""
    norm = path.replace("\\", "/").lstrip("./")
    parts = [p for p in norm.split("/") if p]
    if len(parts) >= 3 and parts[0] in {"src", "apps", "packages", "plugins", "tools"}:
        return f"{parts[0]}/{parts[1]}"
    if len(parts) >= 2:
        return parts[0]
    suffix = Path(norm).suffix.lower().lstrip(".")
    return f"root:{suffix}" if suffix else "root"


def select_cross_layer_neighbors(
    seeds: list[str],
    by_seed: dict[str, list[dict[str, str]]],
    *,
    repo: Path | None = None,
    max_items: int = 4,
    enabled: bool | None = None,
) -> list[dict[str, str]]:
    """Pick 1 representative AST neighbor per distinct connected architectural layer."""
    active = _resolve_bool_toggle(
        "ANISGUARD_CROSS_LAYER_PACK",
        "cross_layer_pack",
        repo=repo,
        explicit=enabled,
        default=True,
    )
    if not active or not seeds or not by_seed or max_items <= 0:
        return []
    seed_set = {s.replace("\\", "/").lstrip("./") for s in seeds}
    seed_areas = {classify_architectural_area(s) for s in seed_set}
    degree: dict[str, int] = {}
    relation_of: dict[str, tuple[str, str]] = {}
    for seed in seeds:
        for edge in by_seed.get(seed) or []:
            neighbor = str(edge.get("neighbor") or "").replace("\\", "/").lstrip("./")
            if not neighbor or neighbor in seed_set:
                continue
            degree[neighbor] = degree.get(neighbor, 0) + 1
            relation_of.setdefault(
                neighbor, (str(edge.get("direction") or "rel"), seed)
            )
    if not degree:
        return []
    by_area: dict[str, list[str]] = {}
    for path in sorted(degree, key=lambda p: (-degree[p], p)):
        by_area.setdefault(classify_architectural_area(path), []).append(path)
    ordered_areas = sorted(
        by_area,
        key=lambda area: (area in seed_areas, -len(by_area[area]), area),
    )
    chosen: list[dict[str, str]] = []
    for area in ordered_areas:
        if len(chosen) >= max_items:
            break
        rep = by_area[area][0]
        direction, via = relation_of[rep]
        chosen.append(
            {
                "area": area,
                "path": rep,
                "direction": direction,
                "via": via,
                "external_layer": str(area not in seed_areas).lower(),
            }
        )
    return chosen


def format_cross_layer_line(items: list[dict[str, str]]) -> str:
    """Format cross-layer representatives into one compact line."""
    external = [row for row in items if row.get("external_layer") == "true"]
    chosen = external if external else items
    if not chosen:
        return ""
    rendered = ", ".join(f"{row['area']}:{row['path']}" for row in chosen[:4])
    return f"- [Cross-Layer Coverage] {rendered}"


# ---------------------------------------------------------------------------
# 3. Active Reviewed Negative Invariants
# ---------------------------------------------------------------------------


def _tokenize_domain(text: str) -> set[str]:
    tokens: set[str] = set()
    for raw in _DOMAIN_TOKEN_RE.findall(text):
        low = raw.lower().strip(".-_/")
        if len(low) >= 3 and low not in _STOP_WORDS:
            tokens.add(low)
    return tokens


def _extract_json_constraint_paths(obj: dict[str, Any]) -> list[str]:
    sc = obj.get("source_check")
    raw_paths = (
        sc.get("paths")
        if isinstance(sc, dict) and isinstance(sc.get("paths"), list)
        else (obj.get("paths") if isinstance(obj.get("paths"), list) else [])
    )
    return [str(p) for p in raw_paths[:3] if str(p).strip()]


def _parse_core_invariant_line(body: str) -> str:
    marker = "[NEGATIVE CONSTRAINT]"
    if marker in body:
        brace = body.find("{", body.find(marker))
        if brace != -1:
            try:
                obj = json.loads(body[brace:])
            except json.JSONDecodeError:
                # silent-fallback-allow: fallback to raw bullet text if truncated JSON
                obj = None
            if isinstance(obj, dict):
                raw_text = obj.get("text") or obj.get("rule")
                if isinstance(raw_text, str) and raw_text.strip():
                    clean_paths = _extract_json_constraint_paths(obj)
                    suffix = f" (`{'`, `'.join(clean_paths)}`)" if clean_paths else ""
                    return (raw_text.strip() + suffix)[:220]
    return body[:220]


def _split_core_memory_sections(raw: str) -> list[list[str]]:
    sections: list[list[str]] = []
    current: list[str] = []
    for line in raw.splitlines():
        if line.lstrip().startswith("#"):
            if current:
                sections.append(current)
            current = [line]
        else:
            current.append(line)
    if current:
        sections.append(current)
    return sections


def _section_is_inactive(lines: list[str]) -> bool:
    for line in lines:
        low = line.strip().lower()
        if _INACTIVE_STATUS_RE.match(low) or _SUPERSEDED_BY_RE.match(low):
            return True
    return False


def _extract_section_invariant_rules(lines: list[str]) -> list[dict[str, str]]:
    if _section_is_inactive(lines):
        return []
    found: list[dict[str, str]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith(("-", "*")):
            continue
        lower_line = stripped.lower()
        if "[superseded" in lower_line or "deprecated:" in lower_line:
            continue
        body = stripped.lstrip("-* ").strip()
        if len(body) >= 16 and _INVARIANT_LINE_RE.search(body):
            found.append(
                {"source": "core_memory.md", "rule": _parse_core_invariant_line(body)}
            )
    return found


def _extract_core_memory_invariants(repo: Path | str) -> list[dict[str, str]]:
    core_path = Path(repo) / _CORE_MEMORY_REL
    if not core_path.is_file() or core_path.is_symlink():
        return []
    try:
        raw = core_path.read_bytes()[:65_536].decode("utf-8", errors="replace")
    except OSError:
        # silent-fallback-allow: optional core_memory.md may be absent in minimal fixtures
        return []
    rules: list[dict[str, str]] = []
    for section in _split_core_memory_sections(raw):
        rules.extend(_extract_section_invariant_rules(section))
        if len(rules) >= 24:
            return rules[:24]
    return rules


def load_repo_negative_invariants(repo: Path) -> list[dict[str, str]]:
    """Load active repo-owned never-do guardrails from Core Memory."""
    seen: set[str] = set()
    deduped: list[dict[str, str]] = []
    for item in _extract_core_memory_invariants(repo):
        key = item["rule"].lower()
        if key not in seen:
            seen.add(key)
            deduped.append(item)
    return deduped


def _exact_rule_anchors(rule: str) -> set[str]:
    anchors = {tok.lower() for tok in _BACKTICK_TOKEN_RE.findall(rule) if len(tok) >= 3}
    for ref in _FILE_REF_RE.findall(rule):
        low = ref.lower()
        anchors.add(low)
        if "/" in low:
            anchors.add(low.rsplit("/", 1)[-1])
    return anchors


def query_negative_invariants_for_prompt(
    repo: Path | str,
    prompt: str | None,
    *,
    max_bytes: int = 360,
    enabled: bool | None = None,
    cfg_obj: dict[str, Any] | None = None,
) -> str:
    """Return matching repo negative guardrails only when prompt shares domain cues."""
    repo_path = Path(repo)
    active = _resolve_bool_toggle(
        "ANISGUARD_NEGATIVE_INVARIANTS",
        "negative_invariants",
        repo=repo_path,
        explicit=enabled,
        default=True,
        cfg_obj=cfg_obj,
    )
    if not active or not prompt or not prompt.strip() or max_bytes < 140:
        return ""
    prompt_tokens = _tokenize_domain(prompt)
    prompt_lower = prompt.lower()
    if not prompt_tokens:
        return ""
    scored: list[tuple[int, str]] = []
    for item in load_repo_negative_invariants(repo_path):
        rule = item["rule"]
        exact_hits = sum(1 for tok in _exact_rule_anchors(rule) if tok in prompt_lower)
        overlap = len(prompt_tokens & _tokenize_domain(rule))
        if exact_hits == 0 and overlap < 2:
            continue
        scored.append((exact_hits * 4 + overlap, rule))
    if not scored:
        return ""
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    lines = ["## Active Repo Invariants (Never-Do Guardrails)"]
    used = len((lines[0] + "\n").encode("utf-8"))
    for _, rule in scored[:2]:
        row = f"- [Avoid] {rule}"
        need = len((row + "\n").encode("utf-8"))
        if used + need > max_bytes:
            break
        lines.append(row)
        used += need
    return "\n".join(lines) if len(lines) > 1 else ""


# ---------------------------------------------------------------------------
# 4. Shadow-Ready Sequential Workflow Predictor (TemporalDirichlet + Successor)
# ---------------------------------------------------------------------------


def _empty_seq_state() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "recent_files": [],
        "order1": {},
        "order2": {},
        "transitions_recorded": 0,
        "shadow_trials": 0,
        "shadow_hits": 0,
        "last_shadow_prediction": {},
        "updated_at": "",
    }


def _load_seq_state(repo: Path | str) -> dict[str, Any]:
    path = Path(repo) / _SEQ_STATE_REL
    if not path.is_file() or path.is_symlink():
        return _empty_seq_state()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        # silent-fallback-allow: corrupted/missing sequential cache resets safely
        return _empty_seq_state()
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        return _empty_seq_state()
    base = _empty_seq_state()
    base.update(data)
    return base


def _atomic_write_json(dest: Path, payload: dict[str, Any]) -> bool:
    if _is_read_only_env() or dest.is_symlink():
        return False
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.parent / f".{dest.name}.{uuid.uuid4().hex}.tmp"
        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_BINARY", 0)
        )
        fd = os.open(tmp, flags, 0o600)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(
                    (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode(
                        "utf-8"
                    )
                )
            os.replace(tmp, dest)
            return True
        finally:
            tmp.unlink(missing_ok=True)
    except OSError as exc:
        sys.stderr.write(
            f"[nuance_harvest] atomic write skipped for {dest.name}: {exc}\n"
        )
        return False


def _prune_transition_table(
    table: dict[str, dict[str, int]], *, max_keys: int = 128, max_targets: int = 16
) -> dict[str, dict[str, int]]:
    totals = sorted(
        table.items(),
        key=lambda kv: (-sum(int(v) for v in kv[1].values()), kv[0]),
    )[:max_keys]
    pruned: dict[str, dict[str, int]] = {}
    for key, counts in totals:
        top_targets = sorted(counts.items(), key=lambda kv: (-int(kv[1]), kv[0]))[
            :max_targets
        ]
        pruned[key] = {k: int(v) for k, v in top_targets if int(v) > 0}
    return pruned


def _dirichlet_probs(counts: dict[str, int], alpha: float = 0.25) -> dict[str, float]:
    if not counts:
        return {}
    total = sum(int(v) for v in counts.values()) + alpha * max(1, len(counts))
    return {k: (int(v) + alpha) / total for k, v in counts.items() if int(v) > 0}


def _successor_two_step(
    order1: dict[str, dict[str, int]], seed: str, gamma: float = 0.55
) -> dict[str, float]:
    first = _dirichlet_probs(order1.get(seed) or {})
    if not first:
        return {}
    scores: dict[str, float] = dict(first)
    for mid, p1 in first.items():
        second = _dirichlet_probs(order1.get(mid) or {})
        for nxt, p2 in second.items():
            if nxt != seed:
                scores[nxt] = scores.get(nxt, 0.0) + gamma * p1 * p2
    return scores


def _resolve_seq_context(
    state: dict[str, Any], seeds: list[str]
) -> tuple[str, str, set[str]]:
    recent = [str(p) for p in (state.get("recent_files") or []) if str(p)]
    context = [s.replace("\\", "/").lstrip("./") for s in seeds if s] or recent[-2:]
    if not context:
        return "", "", set()
    last = context[-1]
    prev = (
        context[-2]
        if len(context) >= 2
        else (recent[-2] if len(recent) >= 2 and recent[-1] == last else "")
    )
    return prev, last, set(context)


def _blend_seq_scores(state: dict[str, Any], prev: str, last: str) -> dict[str, float]:
    order1 = state.get("order1") or {}
    order2 = state.get("order2") or {}
    scores: dict[str, float] = {}
    if prev:
        for nxt, prob in _dirichlet_probs(
            order2.get(f"{prev} -> {last}") or {}
        ).items():
            scores[nxt] = scores.get(nxt, 0.0) + 0.55 * prob
    for nxt, prob in _dirichlet_probs(order1.get(last) or {}).items():
        scores[nxt] = scores.get(nxt, 0.0) + 0.30 * prob
    for nxt, occ in _successor_two_step(order1, last).items():
        scores[nxt] = scores.get(nxt, 0.0) + 0.15 * occ
    return scores


def _compute_predictions_from_state(
    repo: Path | str, state: dict[str, Any], seeds: list[str], *, top_k: int = 3
) -> list[dict[str, Any]]:
    repo_path = Path(repo)
    if int(state.get("transitions_recorded") or 0) < 3:
        return []
    prev, last, seed_set = _resolve_seq_context(state, seeds)
    if not last:
        return []
    scores = _blend_seq_scores(state, prev, last)
    ranked: list[dict[str, Any]] = []
    for path, score in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0])):
        if path in seed_set or score < 0.15 or not (repo_path / path).is_file():
            continue
        ranked.append({"path": path, "score": round(score, 4)})
        if len(ranked) >= top_k:
            break
    return ranked


def _normalize_local_paths(repo: Path | str, raw_paths: list[str]) -> list[str]:
    repo_path = Path(repo)
    clean: list[str] = []
    for raw in raw_paths:
        rel = str(raw or "").replace("\\", "/").lstrip("./")
        if not rel or rel.startswith(("..", ".agents/", ".git/")):
            continue
        if (repo_path / rel).is_file():
            clean.append(rel)
    return clean


def _seq_lock_context(lock_path: Path):
    try:
        from anisguard.core import token_budget as _tb

        return _tb.advisory_file_lock(lock_path)
    except ImportError:
        # silent-fallback-allow: minimal isolated fixture without token_budget helper
        import contextlib

        return contextlib.nullcontext()


def _resolve_session_seq_bucket(
    state: dict[str, Any], session_id: str
) -> tuple[list[str], dict[str, Any]]:
    clean_sid = str(session_id or "").strip()[:80]
    if clean_sid:
        sessions = state.get("sessions")
        if isinstance(sessions, dict) and isinstance(sessions.get(clean_sid), dict):
            entry = sessions[clean_sid]
            return (
                list(entry.get("recent_files") or []),
                dict(entry.get("last_shadow_prediction") or {}),
            )
        return [], {}
    return (
        list(state.get("recent_files") or []),
        dict(state.get("last_shadow_prediction") or {}),
    )


def _apply_seq_transitions(
    state: dict[str, Any],
    recent: list[str],
    prior_pred: dict[str, Any],
    clean: list[str],
) -> tuple[
    list[str],
    dict[str, dict[str, int]],
    dict[str, dict[str, int]],
    int,
    list[list[str]],
    list[list[str]],
]:
    order1: dict[str, dict[str, int]] = dict(state.get("order1") or {})
    order2: dict[str, dict[str, int]] = dict(state.get("order2") or {})
    prior_list = [str(x) for x in (prior_pred.get("predicted") or [])]
    prior_seeds = set(str(x) for x in (prior_pred.get("based_on") or []))
    added = 0
    rec_o1: list[list[str]] = []
    rec_o2: list[list[str]] = []
    for rel in clean:
        if recent and recent[-1] == rel:
            continue
        if prior_list and rel not in prior_seeds:
            state["shadow_trials"] = int(state.get("shadow_trials") or 0) + 1
            if rel in prior_list:
                state["shadow_hits"] = int(state.get("shadow_hits") or 0) + 1
            prior_list = []
        if recent:
            prev = recent[-1]
            bucket = dict(order1.get(prev) or {})
            bucket[rel] = int(bucket.get(rel) or 0) + 1
            order1[prev] = bucket
            rec_o1.append([prev, rel])
            if len(recent) >= 2:
                bkey = f"{recent[-2]} -> {prev}"
                b2 = dict(order2.get(bkey) or {})
                b2[rel] = int(b2.get(rel) or 0) + 1
                order2[bkey] = b2
                rec_o2.append([bkey, rel])
            added += 1
        recent.append(rel)
    return recent, order1, order2, added, rec_o1, rec_o2


def _update_client_transitions(
    state: dict[str, Any], client: str, rec_o1: list[list[str]]
) -> None:
    clean_client = str(client or "").strip().lower()[:64]
    if not clean_client or not rec_o1:
        return
    ct_map = dict(state.get("client_transitions") or {})
    table = dict(ct_map.get(clean_client) or {})
    for prev, nxt in rec_o1:
        bucket = dict(table.get(prev) or {})
        bucket[nxt] = int(bucket.get(nxt) or 0) + 1
        table[prev] = bucket
    ct_map[clean_client] = _prune_transition_table(table, max_keys=64, max_targets=12)
    if len(ct_map) > 16:
        top_clients = sorted(
            ct_map.items(),
            key=lambda kv: (
                -sum(sum(int(v) for v in b.values()) for b in kv[1].values()),
                kv[0],
            ),
        )[:16]
        ct_map = dict(top_clients)
    state["client_transitions"] = ct_map


def _store_session_seq_bucket(
    state: dict[str, Any],
    session_id: str,
    recent: list[str],
    prediction: dict[str, Any],
    now_iso: str,
) -> None:
    clean_sid = str(session_id or "").strip()[:80]
    if not clean_sid:
        return
    sessions = state.get("sessions")
    if not isinstance(sessions, dict):
        sessions = {}
    sessions[clean_sid] = {
        "recent_files": recent[-32:],
        "last_shadow_prediction": prediction,
        "updated_at": now_iso,
    }
    if len(sessions) > 24:
        ordered = sorted(
            sessions.items(),
            key=lambda kv: str((kv[1] or {}).get("updated_at") or ""),
        )[-24:]
        sessions = dict(ordered)
    state["sessions"] = sessions


def record_sequential_transition(
    repo: Path | str,
    touched_paths: list[str],
    *,
    mode: str | None = None,
    session_id: str = "",
    client: str = "",
    cfg_obj: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Record ordered file transitions and score prior shadow predictions."""
    repo_path = Path(repo)
    eff_mode = resolve_sequential_mode(repo_path, explicit=mode, cfg_obj=cfg_obj)
    if eff_mode == "off" or _is_read_only_env():
        return {"mode": eff_mode, "recorded": False}
    clean = _normalize_local_paths(repo_path, touched_paths)
    if not clean:
        return {"mode": eff_mode, "recorded": False}
    seq_path = repo_path / _SEQ_STATE_REL
    with _seq_lock_context(seq_path.with_name(".sequential-workflow.lock")):
        state = _load_seq_state(repo_path)
        prior_recent, prior_pred = _resolve_session_seq_bucket(state, session_id)
        initial_len = len(prior_recent)
        recent, order1, order2, added, rec_o1, rec_o2 = _apply_seq_transitions(
            state, prior_recent, prior_pred, clean
        )
        if added == 0 and len(recent) == initial_len:
            return {"mode": eff_mode, "recorded": False}
        trimmed_recent = recent[-32:]
        state["recent_files"] = trimmed_recent
        state["order1"] = _prune_transition_table(order1)
        state["order2"] = _prune_transition_table(order2)
        _update_client_transitions(state, client, rec_o1)
        state["transitions_recorded"] = (
            int(state.get("transitions_recorded") or 0) + added
        )
        preds = _compute_predictions_from_state(repo_path, state, trimmed_recent[-2:])
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        prediction = {
            "based_on": trimmed_recent[-2:],
            "predicted": [row["path"] for row in preds],
            "scores": preds,
            "recorded_at_epoch": round(now_dt.timestamp(), 3),
        }
        state["last_shadow_prediction"] = prediction
        _store_session_seq_bucket(
            state, session_id, trimmed_recent, prediction, now_iso
        )
        state["updated_at"] = now_iso
        ok = _atomic_write_json(seq_path, state)
    return {
        "mode": eff_mode,
        "recorded": ok,
        "client": str(client or "").strip().lower()[:64],
        "recorded_order1": rec_o1,
        "recorded_order2": rec_o2,
        "transitions_recorded": state["transitions_recorded"],
        "shadow_trials": state["shadow_trials"],
        "shadow_hits": state["shadow_hits"],
        "predicted": [row["path"] for row in preds],
    }


def record_sequential_handoff_chain(
    repo: Path | str,
    chain_paths: list[str],
    *,
    client: str = "",
    mode: str | None = None,
    cfg_obj: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Statelessly record intra-handoff order1/order2 transitions without mutating live recent_files or shadow stats."""
    repo_path = Path(repo)
    eff_mode = resolve_sequential_mode(repo_path, explicit=mode, cfg_obj=cfg_obj)
    if eff_mode == "off" or _is_read_only_env():
        return {"mode": eff_mode, "recorded": False}
    clean = _normalize_local_paths(repo_path, chain_paths)
    if len(clean) < 2:
        return {"mode": eff_mode, "recorded": False}
    seq_path = repo_path / _SEQ_STATE_REL
    with _seq_lock_context(seq_path.with_name(".sequential-workflow.lock")):
        state = _load_seq_state(repo_path)
        order1 = dict(state.get("order1") or {})
        order2 = dict(state.get("order2") or {})
        rec_o1: list[list[str]] = []
        rec_o2: list[list[str]] = []
        for idx in range(1, len(clean)):
            src, dst = clean[idx - 1], clean[idx]
            if src == dst:
                continue
            bucket = dict(order1.get(src) or {})
            bucket[dst] = int(bucket.get(dst) or 0) + 1
            order1[src] = bucket
            rec_o1.append([src, dst])
            if idx >= 2 and clean[idx - 2] != src:
                ctx_key = f"{clean[idx - 2]} -> {src}"
                b2 = dict(order2.get(ctx_key) or {})
                b2[dst] = int(b2.get(dst) or 0) + 1
                order2[ctx_key] = b2
                rec_o2.append([ctx_key, dst])
        if not rec_o1:
            return {"mode": eff_mode, "recorded": False}
        state["order1"] = _prune_transition_table(order1)
        state["order2"] = _prune_transition_table(order2)
        _update_client_transitions(state, client, rec_o1)
        state["transitions_recorded"] = int(
            state.get("transitions_recorded") or 0
        ) + len(rec_o1)
        state["updated_at"] = datetime.now(timezone.utc).isoformat()
        ok = _atomic_write_json(seq_path, state)
    return {
        "mode": eff_mode,
        "recorded": ok,
        "client": str(client or "").strip().lower()[:64],
        "recorded_order1": rec_o1,
        "recorded_order2": rec_o2,
        "transitions_recorded": state["transitions_recorded"],
    }


def _decrement_transition_pairs(
    table: dict[str, dict[str, int]], pairs: list[list[str]]
) -> int:
    removed = 0
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2:
            continue
        src, dst = str(pair[0]), str(pair[1])
        bucket = table.get(src)
        if not isinstance(bucket, dict) or dst not in bucket:
            continue
        cur = int(bucket.get(dst) or 0) - 1
        if cur > 0:
            bucket[dst] = cur
        else:
            bucket.pop(dst, None)
        if not bucket:
            table.pop(src, None)
        removed += 1
    return removed


def reverse_sequential_handoff_transitions(
    repo: Path | str,
    *,
    order1_pairs: list[list[str]],
    order2_pairs: list[list[str]] = (),
    client: str = "",
) -> dict[str, Any]:
    """Deterministically undo recorded sequential workflow transitions for a reversed receipt."""
    if _is_read_only_env() or not order1_pairs:
        return {"status": "skipped", "reversed": 0}
    repo_path = Path(repo)
    seq_path = repo_path / _SEQ_STATE_REL
    with _seq_lock_context(seq_path.with_name(".sequential-workflow.lock")):
        state = _load_seq_state(repo_path)
        o1 = dict(state.get("order1") or {})
        o2 = dict(state.get("order2") or {})
        rev1 = _decrement_transition_pairs(o1, list(order1_pairs))
        _decrement_transition_pairs(o2, list(order2_pairs or []))
        state["order1"] = o1
        state["order2"] = o2
        clean_client = str(client or "").strip().lower()[:64]
        ct_map = state.get("client_transitions")
        if (
            clean_client
            and isinstance(ct_map, dict)
            and isinstance(ct_map.get(clean_client), dict)
        ):
            _decrement_transition_pairs(ct_map[clean_client], list(order1_pairs))
            if not ct_map[clean_client]:
                ct_map.pop(clean_client, None)
        state["transitions_recorded"] = max(
            0, int(state.get("transitions_recorded") or 0) - rev1
        )
        state["updated_at"] = datetime.now(timezone.utc).isoformat()
        _atomic_write_json(seq_path, state)
    return {"status": "reversed", "reversed": rev1}


def predict_next_workflow_files(
    repo: Path,
    seed_paths: list[str] | None = None,
    *,
    top_k: int = 3,
    mode: str | None = None,
    cfg_obj: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Predict likely next files from ordered edit history (read-only)."""
    eff_mode = resolve_sequential_mode(repo, explicit=mode, cfg_obj=cfg_obj)
    state = _load_seq_state(repo)
    preds = (
        []
        if eff_mode == "off"
        else _compute_predictions_from_state(
            repo, state, list(seed_paths or []), top_k=top_k
        )
    )
    trials = int(state.get("shadow_trials") or 0)
    hits = int(state.get("shadow_hits") or 0)
    return {
        "mode": eff_mode,
        "transitions_recorded": int(state.get("transitions_recorded") or 0),
        "shadow_trials": trials,
        "shadow_hits": hits,
        "shadow_hit_rate": round(hits / trials, 4) if trials > 0 else 0.0,
        "predictions": preds,
    }


def format_sequential_predictions_section(
    repo: Path,
    seed_paths: list[str],
    *,
    max_bytes: int = 260,
    mode: str | None = None,
    cfg_obj: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Return live prompt hint only when mode=='on'; shadow mode logs zero prompt bytes."""
    info = predict_next_workflow_files(
        repo, seed_paths, top_k=3, mode=mode, cfg_obj=cfg_obj
    )
    eff_mode = info["mode"]
    if eff_mode != "on" or not info["predictions"] or max_bytes < 100:
        return "", info
    rendered = ", ".join(
        f"{row['path']} ({row['score']:.2f})" for row in info["predictions"][:3]
    )
    section = (
        f"## Predicted Next Files (Sequential Workflow)\n- Likely next: {rendered}"
    )
    if len(section.encode("utf-8")) > max_bytes:
        section = section.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")
    return section, info


def summarize_nuance_harvest(repo: Path) -> dict[str, Any]:
    """Doctor/transparency summary of active nuance toggles and shadow hit-rate."""
    toggles = get_nuance_toggle_states(repo)
    seq = predict_next_workflow_files(repo, mode=toggles["sequential_predictor"])
    state = _load_seq_state(repo)
    return {
        "toggles": toggles,
        "negative_invariants_loaded": len(load_repo_negative_invariants(repo)),
        "sequential_predictor": {
            "mode": seq["mode"],
            "transitions_recorded": seq["transitions_recorded"],
            "shadow_trials": seq["shadow_trials"],
            "shadow_hits": seq["shadow_hits"],
            "shadow_hit_rate": seq["shadow_hit_rate"],
            "last_shadow_prediction": (state.get("last_shadow_prediction") or {}).get(
                "predicted", []
            ),
        },
    }
