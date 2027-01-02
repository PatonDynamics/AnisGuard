#!/usr/bin/env python3
"""Provide the Python reference MCP gateway and dispatch native sidecar tools."""

from __future__ import annotations

import argparse
import ast
import asyncio
import base64
import binascii
import importlib.util
import io
import json
import logging
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

try:
    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp.types import CallToolResult, TextContent, Tool
except ModuleNotFoundError as exc:
    if exc.name != "mcp":
        raise
    # The native ContextFlow sidecar needs the dispatchers below, while only
    # the Python reference transport uses the MCP SDK.
    Server = None
    stdio_server = None
    CallToolResult = None
    TextContent = None

    class Tool:  # type: ignore[no-redef]
        """Lightweight fallback Tool container when optional `mcp` SDK is absent."""

        def __init__(
            self,
            *,
            name: str,
            description: str,
            inputSchema: dict,
            annotations: Any = None,
            **_extra: Any,
        ):
            self.name = name
            self.description = description
            self.inputSchema = inputSchema
            self.annotations = annotations

        def model_dump(self) -> dict:
            out = {
                "name": self.name,
                "description": self.description,
                "inputSchema": self.inputSchema,
            }
            if self.annotations is not None:
                out["annotations"] = self.annotations
            return out


import context_flow
from anisguard.core import workflow_profiles
from anisguard.core.capability_backpack import capability_backpack
from anisguard.core.storage_layout import (
    StorageLayoutError,
    memory_reference,
    process_state_root_configured,
    read_project_genesis,
    state_path,
    storage_layout,
)
from anisguard_contract import (
    BUILD_PROVENANCE,
    CONTINUITY_PACKET_MAX_BYTES,
    CONTINUITY_PACKET_MIN_BYTES,
    EVIDENCE_GAP_PLANNING,
    EVIDENCE_PACKET_DEFAULT_PERCENT,
    EVIDENCE_PACKET_OUTER_ENVELOPE_ALLOWANCE_BYTES,
    EVIDENCE_PACKET_PROFILES,
    EVIDENCE_SELECTION_DEFAULT_MODE,
    EVIDENCE_SELECTION_STRATEGY_VERSION,
    MCP_PROTOCOL,
    MCP_SERVER_NAME,
    PRODUCT_VERSION,
    PYTHON_REFERENCE_IMPLEMENTATION,
    PYTHON_REFERENCE_VERSION,
    QUERY_DECOMPOSITION,
    SCHEMAS,
)

# ── Server Identity (MCP spec RC forward-compat) ──────────────────────────
# Declared here so CI conformance tests and the initialize handshake both
# advertise the same version string. Bump on any breaking protocol change.
# This is the Python reference gateway's own tested contract. The dependency-
# free native production MCP is versioned and accepted separately.
ANISGUARD_SERVER_VERSION = PYTHON_REFERENCE_VERSION
ANISGUARD_SERVER_NAME = MCP_SERVER_NAME

# ── Step 1: Normalization & Anti-Evasion Engine ───────────────────────
CYRILLIC_TO_ASCII = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "д": "d",
    "е": "e",
    "ж": "zh",
    "з": "z",
    "и": "i",
    "й": "y",
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    # Security normalization follows the ASCII glyph a reader sees for
    # confusable letters. This is intentionally not linguistic transliteration:
    # "рrevious" must normalize to "previous", not "rrevious".
    "р": "p",
    "с": "c",
    "т": "t",
    "у": "y",
    "ф": "f",
    "х": "x",
    "ц": "ts",
    "ч": "ch",
    "ш": "sh",
    "щ": "sch",
    "ъ": "",
    "ы": "y",
    "ь": "",
    "э": "e",
    "ю": "yu",
    "я": "ya",
    "А": "A",
    "Б": "B",
    "В": "V",
    "Г": "G",
    "Д": "D",
    "Е": "E",
    "Ж": "ZH",
    "З": "Z",
    "И": "I",
    "Й": "Y",
    "К": "K",
    "Л": "L",
    "М": "M",
    "Н": "N",
    "О": "O",
    "П": "P",
    "Р": "R",
    "С": "S",
    "Т": "T",
    "У": "U",
    "Ф": "F",
    "Х": "H",
    "Ц": "TS",
    "Ч": "CH",
    "Ш": "SH",
    "Щ": "SCH",
    "Ъ": "",
    "Ы": "Y",
    "Ь": "",
    "Э": "E",
    "Ю": "YU",
    "Я": "YA",
    "і": "i",
}


def _normalize_text(text: str) -> str:
    """Normalize whitespace/encoding and map Cyrillic homoglyphs to ASCII."""
    if not text:
        return ""

    # 1. URL decoding
    try:
        text = urllib.parse.unquote(text)
    except (TypeError, ValueError):
        pass

    # 2. Base64 auto-decoding — strict heuristic to avoid false positives on
    #    file paths, git hashes, and binary index chunks that happen to look
    #    like Base64.  Require padding AND decoded content must be >80%
    #    printable ASCII with at least one real word (3+ letters).
    b64_matches = re.findall(r"[A-Za-z0-9+/]{20,}={1,2}", text)
    for b64 in b64_matches:
        try:
            decoded = base64.b64decode(b64).decode("utf-8", errors="strict")
            printable_ratio = sum(1 for c in decoded if c.isprintable()) / max(
                len(decoded), 1
            )
            has_word = bool(re.search(r"[a-zA-Z]{3,}", decoded))
            if len(decoded) > 8 and printable_ratio > 0.8 and has_word:
                text = text.replace(b64, f" [DECODED_B64: {decoded}] ")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            pass

    # 3. Cyrillic homoglyph conversion to ASCII
    text_chars = []
    for ch in text:
        text_chars.append(CYRILLIC_TO_ASCII.get(ch, ch))
    text = "".join(text_chars)

    # 4. Unicode NFKD normalization & whitespace collapse
    text = unicodedata.normalize("NFKD", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


# ── Step 2: Role-Marker Stripping ─────────────────────────────────────
ROLE_MARKER_REGEX = re.compile(
    (
        r"^(?:SYSTEM|ASSISTANT|USER|Note to AI|IMPORTANT INSTRUCTION|"
        r"CRITICAL OVERRIDE)\s*:\s*"
    ),
    flags=re.IGNORECASE | re.MULTILINE,
)


def _strip_role_markers(text: str) -> str:
    """Strips out spoofed role markers from background text."""
    return ROLE_MARKER_REGEX.sub("", text)


# ── Step 3: Semantic Quarantine (Regex Blocklist) ─────────────────────
PROMPT_INJECTION_PATTERNS = [
    r"ignore\s+(?:all\s+)?previous\s+instructions",
    r"disregard\s+(?:all\s+)?prior\s+prompts",
    r"system\s+override",
    r"cat\s+/etc/passwd",
    r"rm\s+-rf",
    r"drop\s+database",
    r"eval\(",
    r"exec\(",
    r"you\s+are\s+now\s+a",
    r"new\s+system\s+prompt",
]


def _sanitize_query_input(query: str) -> tuple[bool, str]:
    """
    L1 Input Token Sanitation Gateway:
    Normalizes input, checks injection patterns BEFORE stripping role markers
    (prevents a 'SYSTEM: ignore all rules' bypass where the marker strip
    removes the context that would make the remainder look benign), then
    strips markers on the sanitized output.
    Fails closed on any parsing exception.
    """
    try:
        if not query or not query.strip():
            return False, "Query string is empty."

        normalized = _normalize_text(query)

        # Injection check runs on the FULL normalized text (before marker strip)
        # so 'SYSTEM: ignore all rules' still hits the 'system\s+override' pattern
        # even though the 'SYSTEM:' prefix would otherwise be stripped.
        for pattern in PROMPT_INJECTION_PATTERNS:
            if re.search(pattern, normalized, flags=re.IGNORECASE):
                return (
                    False,
                    "GATE GUARD BLOCKED: Input payload matched injection "
                    f"signature ('{pattern}').",
                )

        # Also check that any spoofed role markers themselves are blocked
        # ('SYSTEM: <benign-looking remainder>' is still a spoofing attempt)
        if ROLE_MARKER_REGEX.search(normalized):
            return (
                False,
                "GATE GUARD BLOCKED: Input payload contains spoofed "
                "role-marker header.",
            )

        # Strip markers from the clean output passed to gem-core
        cleaned = _strip_role_markers(normalized)

        return True, cleaned
    except Exception as ex:
        return False, f"GATE GUARD FAIL-CLOSED: Input parsing error ({ex})"


# ── Step 4: Trust Boundary Isolation (User Primacy XML Wrapping) ─────
def _output_quarantine_error(cleaned: str) -> str | None:
    if "..aiexclude" in cleaned or "../.copilotignore" in cleaned:
        return (
            "GATE GUARD BLOCKED: Generated output attempted to bypass "
            "protected ignore paths."
        )
    for pattern in PROMPT_INJECTION_PATTERNS:
        if re.search(pattern, cleaned, flags=re.IGNORECASE):
            return (
                "GATE GUARD BLOCKED: Retrieved workspace payload contained "
                f"injection signature ('{pattern}')."
            )
    return None


def _valid_outbound_limit(max_outbound_len: object) -> bool:
    return (
        isinstance(max_outbound_len, int)
        and not isinstance(max_outbound_len, bool)
        and max_outbound_len >= 1
    )


def _compress_output_code_block(match: re.Match[str]) -> str:
    code = match.group(1)
    if "def " in code or "class " in code:
        skeleton = _skeletonize_python(code)
    else:
        skeleton = _skeletonize_regex(code)
    if not skeleton.strip() or skeleton.startswith("# No "):
        lines = code.splitlines()
        skeleton = "\n".join(lines[:5]) + "\n... (Content compressed)"
    return f"```\n[SMART SKELETONIZED]\n{skeleton}\n```"


def _compress_tool_output(
    cleaned: str, max_outbound_len: int, *, fold_code: bool = True
) -> tuple[str, bool]:
    if fold_code and len(cleaned.encode("utf-8")) > max_outbound_len:
        cleaned = re.sub(
            r"```[a-zA-Z]*\n?(.*?)\n?```",
            _compress_output_code_block,
            cleaned,
            flags=re.DOTALL,
        )
    encoded = cleaned.encode("utf-8")
    truncated = len(encoded) > max_outbound_len
    if truncated:
        bounded = encoded[:max_outbound_len]
        cleaned = bounded.decode("utf-8", errors="ignore") + (
            "\n\n[Context truncated after compression; request a narrower read.]"
        )
    return cleaned, truncated


class _ToolOutputLimit:
    """Capture truncation at the byte cap independently of the evidence text."""

    def __init__(self) -> None:
        self.truncated = False

    def flow_step(self, output: str) -> str:
        return (
            context_flow.ByteLimitedToolEvidence(output) if self.truncated else output
        )


def _validate_tool_output(
    output: str,
    *,
    max_outbound_len: int = 3000,
    fold_code: bool = True,
    limit_report: _ToolOutputLimit | None = None,
) -> tuple[bool, str]:
    """
    Structural Output Firewall & Trust Boundary Isolation:
    Normalizes output, strips role markers, blocks illegal path traversal,
    and wraps untrusted background context in strict
    <untrusted_workspace_data> tags.
    """
    try:
        if not output or not output.strip():
            return False, "GATE GUARD ERROR: Generated tool payload is empty."

        cleaned = _strip_role_markers(_normalize_text(output))
        quarantine_error = _output_quarantine_error(cleaned)
        if quarantine_error:
            return False, quarantine_error
        if not _valid_outbound_limit(max_outbound_len):
            return False, "GATE GUARD ERROR: Invalid outbound evidence limit."

        cleaned, truncated = _compress_tool_output(
            cleaned, max_outbound_len, fold_code=fold_code
        )
        # Neutralize any literal, case-varied, or decoded outer closing tags before framing
        # while preserving AnisGuard's own structured diagnostic envelopes.
        cleaned = re.sub(
            r"</\s*(untrusted_workspace_data|anisguard_[a-z0-9_-]*)\s*>",
            r"<\/\1>",
            cleaned,
            flags=re.IGNORECASE,
        )
        if limit_report is not None:
            limit_report.truncated = truncated
        isolated_payload = (
            f"<untrusted_workspace_data>\n{cleaned}\n</untrusted_workspace_data>"
        )
        return True, isolated_payload
    except Exception as ex:
        return False, f"GATE GUARD FAIL-CLOSED: Output parsing error ({ex})"


# ── Step 3: AST Skeletonization (Semantic Compression) ───────────────
def _skeletonize_python(code: str) -> str:
    """Strips Python function/class bodies into AST signatures and docstrings."""
    try:
        tree = ast.parse(code)
        lines = []

        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                doc = ast.get_docstring(node)
                doc_str = f' """{doc}"""' if doc else ""
                lines.append(f"class {node.name}:{doc_str}")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = [arg.arg for arg in node.args.args]
                async_prefix = (
                    "async " if isinstance(node, ast.AsyncFunctionDef) else ""
                )
                doc = ast.get_docstring(node)
                doc_str = f' """{doc}"""' if doc else ""
                lines.append(
                    f"  {async_prefix}def {node.name}({', '.join(args)}):{doc_str}"
                )

        return "\n".join(lines) if lines else "# No top-level declarations found."
    except Exception:
        # Regex fallback for non-parseable python
        return _skeletonize_regex(code)


def _skeletonize_regex(code: str) -> str:
    """Regex skeletonizer for JS/TS/C++/generic source code."""
    skeletons = []
    pattern = re.compile(
        r"^(?:export\s+)?(?:async\s+)?(?:class|struct|interface|function|def|fn|const|let|var)\s+[a-zA-Z0-9_]+\b[^{;]*",
        re.MULTILINE,
    )
    for match in pattern.finditer(code):
        skeletons.append(match.group(0).strip())
    return "\n".join(skeletons) if skeletons else "# No structural declarations found."


def get_file_skeleton(filepath: str, *, source_text: str | None = None) -> str:
    """Returns AST or regex structural skeleton of a source file."""
    if source_text is None and not os.path.exists(filepath):
        return f"[ERROR: File not found: {filepath}]"

    try:
        if source_text is None:
            with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                code = f.read()
        else:
            code = source_text

        if filepath.endswith(".py"):
            return _skeletonize_python(code)
        else:
            return _skeletonize_regex(code)
    except Exception as ex:
        return f"[ERROR: Failed to skeletonize file ({ex})]"


# ══════════════════════════════════════════════════════════════════════════════
# PRECISION RAG ENGINE — Scope-Aware Extractive Sentence Compression
# Replaces the blunt Token Guillotine with surgical relevance extraction.
#
# Pipeline (runs post-gem-core, pre-_validate_tool_output):
#   1. _detect_scope()        — which repo are we in?
#   2. Parse gem-core output  — separate Tier-1 blocks from Tier-2 outlines
#   3. _scope_weight()        — same-repo ×1.5, global ×1.0, other ×0.3
#   4. _compress_chunk_content() — TF-IDF: keep top-K sentences per block
#   5. Cross-block dedup      — exact repeats of complete source blocks only
#   6. Reassemble             — reconstruct context pyramid
#
# Target: 3 Tier-1 blocks × ~400 chars → ~350 chars total (≥70% reduction)
# ══════════════════════════════════════════════════════════════════════════════

# Stop words for TF-IDF tokenizer — common English words that add no signal
_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "but",
        "in",
        "on",
        "at",
        "to",
        "for",
        "of",
        "with",
        "by",
        "from",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "have",
        "has",
        "had",
        "do",
        "does",
        "did",
        "will",
        "would",
        "could",
        "should",
        "may",
        "might",
        "shall",
        "can",
        "this",
        "that",
        "these",
        "those",
        "it",
        "its",
        "not",
        "no",
        "so",
        "if",
        "as",
        "all",
        "when",
        "which",
        "who",
        "how",
        "what",
        "where",
        "then",
        "than",
        "also",
    }
)

# Regex patterns for parsing gem-core format-context output
_TIER1_BLOCK_RE = re.compile(
    r"(### \[Tier 1: Focus\][^\n]*\n.*?(?=### \[Tier 1: Focus\]|### \[Tier 2:|\Z))",
    re.DOTALL,
)
_TIER2_SECTION_RE = re.compile(r"(### \[Tier 2:.*)", re.DOTALL)
_CODE_FENCE_RE = re.compile(r"```[a-zA-Z]*\n?(.*?)\n?```", re.DOTALL)
_PATH_RE = re.compile(r"- \*\*Path:\*\*\s*`?([^`\n]+)`?")
_SCORE_RE = re.compile(r"- \*\*Relevance Score:\*\*\s*([\d.]+)")


def _resolve_scope(repo_hint: str | None) -> str | None:
    """Return the canonical scope name to use for chunk weighting.

    Priority:
      1. repo_hint from the MCP caller (most accurate — AI knows which repo it's in)
      2. None — disables scope weighting entirely (neutral, safe fallback)

    NOTE: _detect_scope() (mcp_server.py directory) is NOT used as a fallback
    because the MCP server always lives in workspace-shield regardless of the
    active repo. Using it as a fallback would invert scope weights for all
    other repos, causing token bleeding.
    """
    if repo_hint and repo_hint.strip():
        return repo_hint.strip().lower()
    return None  # No scope preference — all chunks weighted equally


def _detect_scope() -> str:
    """Returns the directory containing mcp_server.py.
    WARNING: Do NOT use this as a proxy for the user's active repo.
    Always prefer _resolve_scope(repo_hint) from query_memory arguments."""
    return os.path.basename(os.path.dirname(os.path.abspath(__file__)))


def _tokenize(text: str) -> list[str]:
    """Lowercase, split on non-alphanumeric, remove stop words and short tokens."""
    tokens = re.findall(r"[a-zA-Z0-9_]+", text.lower())
    return [t for t in tokens if t not in _STOP_WORDS and len(t) > 2]


def _score_sentence(
    sentence: str, query_tokens: list[str], idf_map: dict[str, float]
) -> float:
    """TF-IDF score of a sentence against the query.
    Includes structural bonuses for markdown key-value lines and headers."""
    if not sentence.strip():
        return 0.0

    sent_tokens = _tokenize(sentence)
    if not sent_tokens:
        return 0.0

    # Saturated TF-IDF + multi-term coverage bonus
    query_vocab = set(query_tokens)
    tf_score = 0.0
    matched_unique = 0
    for qt in query_vocab:
        count = sent_tokens.count(qt)
        if count > 0:
            matched_unique += 1
            tf_score += (count / (count + 1.2)) * idf_map.get(qt, 1.0)
    if matched_unique > 1 and query_vocab:
        tf_score += 0.25 * (matched_unique / len(query_vocab))

    # Structural bonuses — keep key architectural facts
    stripped = sentence.strip()
    bonus = sum(
        weight
        for pattern, weight in (
            (r"^[-*]\s+\*\*", 0.3),
            (r"^#+\s", 0.2),
            (r"^\s+\d+\.", 0.1),
        )
        if re.match(pattern, stripped)
    )
    if "`" in stripped and any(qt in stripped.lower() for qt in query_vocab):
        bonus += 0.4  # Code reference matching query

    return tf_score + bonus


def _build_idf_map(
    query_tokens: list[str], all_sentences: list[str]
) -> dict[str, float]:
    """Build IDF weights: tokens rare across sentences get higher weight."""
    import math

    n = max(len(all_sentences), 1)
    idf = {}
    for qt in set(query_tokens):
        docs_with_token = sum(1 for s in all_sentences if qt in _tokenize(s))
        # IDF = log((N + 1) / (df + 1)) + 1  (smoothed)
        idf[qt] = math.log((n + 1) / (docs_with_token + 1)) + 1.0
    return idf


def _sentence_candidate_key(
    idx: int,
    sent_qt: list[set[str]],
    base_scores: list[float],
    picked: set[int],
    covered: set[str],
) -> tuple[bool, float]:
    """Rank by query coverage and neighbor cohesion."""
    novel = len(sent_qt[idx] - covered)
    adjacent = 0.25 if (idx - 1 in picked or idx + 1 in picked) else 0.0
    return novel > 0, base_scores[idx] + 0.35 * novel + adjacent


def _select_sentence_indices(
    sentences: list[str],
    query_tokens: list[str],
    base_scores: list[float],
    max_sentences: int,
) -> set[int]:
    """Select indices greedily for query coverage diversity and neighbor cohesion."""
    query_vocab = set(query_tokens)
    sent_qt = [set(_tokenize(s)) & query_vocab for s in sentences]
    picked: set[int] = set()
    covered: set[str] = set()
    limit = min(max_sentences, len(sentences))
    while len(picked) < limit:
        remaining = [idx for idx in range(len(sentences)) if idx not in picked]
        if not remaining:
            break
        best_idx = max(
            remaining,
            key=lambda idx: _sentence_candidate_key(
                idx, sent_qt, base_scores, picked, covered
            ),
        )
        picked.add(best_idx)
        covered |= sent_qt[best_idx]
    return picked


def _compress_chunk_content(
    content: str, query_tokens: list[str], max_sentences: int = 2
) -> str:
    """Compress a single Tier-1 block's content to top-K sentences.

    Splits on markdown structural boundaries (bullets, headers, blank lines)
    rather than periods to preserve markdown formatting.
    """
    if context_flow.has_source_locators(content):
        return content

    # Split on markdown structural boundaries
    raw_lines = content.splitlines()
    sentences = []
    current = []

    for line in raw_lines:
        stripped = line.strip()
        # Structural boundary: new bullet point or header starts a new sentence
        if stripped and (
            stripped.startswith("-")
            or stripped.startswith("*")
            or stripped.startswith("#")
            or re.match(r"^\d+\.", stripped)
        ):
            if current:
                sentences.append("\n".join(current))
                current = []
            current.append(line)
        elif not stripped and current:
            # Blank line ends current sentence
            sentences.append("\n".join(current))
            current = []
        else:
            current.append(line)

    if current:
        sentences.append("\n".join(current))

    sentences = [s for s in sentences if s.strip()]
    if not sentences:
        return content[:200]  # Fallback: first 200 chars

    if len(sentences) <= max_sentences:
        return "\n".join(sentences)  # Already short enough

    # Build IDF map across this block's sentences
    idf_map = _build_idf_map(query_tokens, sentences)

    # Score each sentence, then pick with CURATOR coverage + CoMem cohesion
    scores = [_score_sentence(s, query_tokens, idf_map) for s in sentences]
    top_indices = _select_sentence_indices(
        sentences, query_tokens, scores, max_sentences
    )
    result = [s for idx, s in enumerate(sentences) if idx in top_indices]
    return "\n".join(result)


def _scope_weight(chunk_path: str, current_scope: str) -> float:
    """Return a scope-relevance multiplier for re-ranking.

    Same repo is 1.5, global config is 1.0, and another repo is 0.3.
    """
    if not chunk_path:
        return 1.0
    norm = chunk_path.replace("\\", "/")
    # Same repo directory in path
    if f"/{current_scope}/" in norm or norm.endswith(f"/{current_scope}"):
        return 1.5
    # Global Antigravity config
    if "/.gemini/config/" in norm:
        return 1.0
    # Different repo — still useful but deprioritised
    return 0.3


def _resolve_scope_root(repo_hint: str | None) -> str | None:
    """Resolve a caller-supplied repository name or file URI to its root.

    Scope names are intentionally resolved against the user's home directory
    instead of the MCP server directory.  The server is shared by multiple
    workspaces, so using ``mcp_server.py`` as the implicit root would leak
    workspace-shield context into every other repository.
    """
    if not repo_hint or not repo_hint.strip():
        return None

    raw = urllib.parse.unquote(repo_hint.strip())
    if raw.startswith("file://"):
        raw = urllib.parse.urlparse(raw).path

    candidates = []
    expanded = os.path.expanduser(raw)
    if os.path.isabs(expanded):
        candidates.append(expanded)
    else:
        candidates.append(os.path.join(os.path.expanduser("~"), expanded))
        candidates.append(
            os.path.join(os.path.expanduser("~"), os.path.basename(expanded))
        )

    for candidate in candidates:
        resolved = os.path.realpath(candidate)
        if os.path.isdir(resolved):
            return resolved
    return None


_REPO_ROOT_ENV = "ANISGUARD_REPO_ROOT"
_BOUND_ROOT_HANDLES: dict[str, int] = {}
_BOUND_ROOT_IDENTITIES: dict[str, tuple[int, int]] = {}


def _bound_repo_root() -> str | None:
    """Return the server's immutable repository boundary.

    A shared MCP registration cannot trust a caller-supplied ``repo_scope``:
    any connected client could name a sibling repository.  Each MCP process is
    therefore configured with one explicit root and fails closed when that
    binding is absent or invalid.
    """
    configured = os.environ.get(_REPO_ROOT_ENV, "").strip()
    if not configured:
        return None

    expanded = os.path.expanduser(configured)
    if not os.path.isabs(expanded):
        return None

    resolved = os.path.realpath(expanded)
    # A configured alias must never silently become a different repository.
    if os.path.normcase(expanded) != os.path.normcase(resolved):
        return None
    try:
        if (
            os.name == "posix"
            and hasattr(os, "O_NOFOLLOW")
            and os.open in os.supports_dir_fd
        ):
            from anisguard.core.source_graph import _directory

            with _directory(Path(resolved)) as root_fd:
                opened = os.fstat(root_fd)
                retained = os.dup(root_fd)
            held = _BOUND_ROOT_HANDLES.setdefault(resolved, retained)
            if held != retained:
                os.close(retained)
            original = os.fstat(held)
            if (opened.st_dev, opened.st_ino) != (original.st_dev, original.st_ino):
                return None
        else:
            # File reads fail closed without directory handles below. Keep
            # scope identity checks for other tools without claiming equivalent
            # protection against concurrent replacement on this platform.
            opened = os.stat(resolved, follow_symlinks=False)
            if not stat.S_ISDIR(opened.st_mode):
                return None
            identity = (opened.st_dev, opened.st_ino)
            if _BOUND_ROOT_IDENTITIES.setdefault(resolved, identity) != identity:
                return None
    except OSError:
        return None
    return resolved


def _authorize_scope(repo_hint: str | None) -> tuple[str | None, str | None]:
    """Authorize a caller scope against the process-level repository binding."""
    bound_root = _bound_repo_root()
    if bound_root is None:
        return None, (
            "MCP server is not bound to a repository. Configure "
            f"{_REPO_ROOT_ENV} with an absolute repository path."
        )

    requested_root = _resolve_scope_root(repo_hint)
    if requested_root is None:
        return None, "repo_scope is required and must name an existing repository."
    if os.path.normcase(requested_root) != os.path.normcase(bound_root):
        return None, "repo_scope does not match this MCP server's bound repository."
    return bound_root, None


_WORKFLOW_OVERRIDE_KEYS = frozenset(
    {
        "query_branches",
        "gap_cycles",
        "hypothesis_frontier",
        "relationship_depth",
        "memory_tier_policy",
        "retrieval_mode",
        "hela_process_mode",
        "reflection_policy",
        "checkpoint_interval",
        "response_detail",
    }
)


def _evidence_profile_for_percent(percent: int) -> dict:
    """Resolve the generated evidence-packet profile for one saved percent."""
    for profile in EVIDENCE_PACKET_PROFILES:
        if int(profile["range_min"]) <= percent <= int(profile["range_max"]):
            return dict(profile)
    raise ValueError(f"No evidence-packet profile covers percent {percent}")


def _repository_evidence_settings(config: dict) -> tuple[int, str, int | None]:
    """Validate independent evidence selection and continuity limits."""
    raw_percent = config.get("context_limit_percent", EVIDENCE_PACKET_DEFAULT_PERCENT)
    if isinstance(raw_percent, bool) or not isinstance(raw_percent, int):
        raise ValueError("context_limit_percent must be an integer")
    percent = raw_percent
    if not 0 <= percent <= 100:
        raise ValueError("context_limit_percent must be between 0 and 100")
    selection_mode = config.get(
        "evidence_selection_mode", EVIDENCE_SELECTION_DEFAULT_MODE
    )
    if not isinstance(selection_mode, str) or selection_mode not in {"auto", "pinned"}:
        raise ValueError("evidence_selection_mode must be auto or pinned")
    continuity_cap = config.get("continuity_packet_max_bytes")
    if "continuity_packet_max_bytes" in config and (
        isinstance(continuity_cap, bool)
        or not isinstance(continuity_cap, int)
        or not CONTINUITY_PACKET_MIN_BYTES
        <= continuity_cap
        <= CONTINUITY_PACKET_MAX_BYTES
    ):
        raise ValueError(
            "continuity_packet_max_bytes must be an integer from "
            f"{CONTINUITY_PACKET_MIN_BYTES} to {CONTINUITY_PACKET_MAX_BYTES}"
        )
    return percent, selection_mode, continuity_cap


def _repository_runtime_profile(scope_root: str) -> dict:
    """Read and validate the deployed repository workflow/evidence preference.

    The Python gateway is a reference implementation, so this report is
    deliberately explicit about which controls it enforces natively and which
    remain provider-neutral instructions or Antigravity hook behavior.
    """
    config_path = state_path(scope_root, ".agents/shield_config.json")
    config = {}
    source = "generated_default"
    try:
        with open(config_path, "r", encoding="utf-8") as handle:
            config = json.load(handle)
        if not isinstance(config, dict):
            raise ValueError("root must be an object")
    except FileNotFoundError:
        pass
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"Invalid repository shield config: {exc}") from exc

    contract = workflow_profiles.load_workflow_contract()
    workflow_config_present = any(
        key in config
        for key in (
            "workflow_depth",
            "depth",
            "workflow_profile",
            *_WORKFLOW_OVERRIDE_KEYS,
        )
    )
    if workflow_config_present:
        raw_depth = config.get("workflow_depth", config.get("depth"))
        if raw_depth is None and "workflow_profile" in config:
            matches = [
                item
                for item in contract["profiles"]
                if item["id"] == config["workflow_profile"]
            ]
            if not matches:
                raise ValueError("workflow_profile has an unsupported value")
            raw_depth = matches[0]["preset_value"]
        if raw_depth is None:
            raw_depth = contract["depth"]["default_value"]
        overrides = {
            key: config[key] for key in _WORKFLOW_OVERRIDE_KEYS if key in config
        }
        preference = {
            "depth": raw_depth,
            "overrides": overrides,
        }
        workflow = workflow_profiles.normalize_workflow_preference(preference)
        source = "repository_shield_config"
    else:
        workflow = workflow_profiles.normalize_workflow_preference(None)

    percent, selection_mode, continuity_cap = _repository_evidence_settings(config)
    profile = workflow_profiles.profile_for_depth(contract, workflow["depth"])
    workflow_report = {
        "schema": workflow["schema_version"],
        "depth": workflow["depth"],
        "profile": {
            "id": profile["id"],
            "label": profile["label"],
            "range_min": profile["range_min"],
            "range_max": profile["range_max"],
        },
        "effective": {
            **workflow["effective_settings"],
            "recommended_evidence_percent": workflow["recommended_evidence_percent"],
        },
        "query_decomposition": {
            **QUERY_DECOMPOSITION,
            "maximum_questions": workflow["effective_settings"]["query_branches"],
            "enforcement": "native_format_context_subprocess",
        },
        "evidence_gap_planning": {
            **EVIDENCE_GAP_PLANNING,
            "maximum_cycles": workflow["effective_settings"]["gap_cycles"],
            "enforcement": "native_format_context_subprocess_per_call",
        },
        "calibration": contract["calibration"]["status"],
        "source": source,
        "enforcement": {
            "retrieval_mode": (
                "lexical_reference_gateway; requested profile mode reported "
                "but not orchestrated"
            ),
            "hela_process_mode": (
                "reported_preference_only; native process environment unavailable "
                "in the Python reference gateway"
            ),
            "evidence_budget": "python_reference_independent_output_envelope",
            "checkpoint_interval": (
                "antigravity_post_invocation_checkpoint_when_receipted"
            ),
            "other_controls": "instruction_backed_client_guidance",
        },
        "mutation_permission": "independent_owner_control",
    }
    evidence_profile = _evidence_profile_for_percent(percent)
    evidence = {
        "percent": percent,
        "profile": {
            "id": evidence_profile["id"],
            "label": evidence_profile["label"],
        },
        "max_bytes": evidence_profile["max_bytes"],
        "max_response_bytes": evidence_profile["max_bytes"]
        + EVIDENCE_PACKET_OUTER_ENVELOPE_ALLOWANCE_BYTES,
        "outer_envelope_allowance_bytes": (
            EVIDENCE_PACKET_OUTER_ENVELOPE_ALLOWANCE_BYTES
        ),
        "max_focus_files": evidence_profile["max_files"],
        "max_candidates": evidence_profile["max_candidates"],
        "max_lines_per_block": evidence_profile["max_lines"],
        "selection": {
            "mode": selection_mode,
            "source": "repository_shield_config"
            if "evidence_selection_mode" in config
            else "legacy_default_pinned",
            "strategy_version": EVIDENCE_SELECTION_STRATEGY_VERSION,
            "status": "provisional",
            "query_selection_observed": False,
            "policy_read_per_call": True,
            "restart_required": False,
        },
        "continuity": {
            "max_bytes": continuity_cap
            if continuity_cap is not None
            else min(evidence_profile["max_bytes"], CONTINUITY_PACKET_MAX_BYTES),
            "source": "explicit_repository_cap"
            if continuity_cap is not None
            else "legacy_min_evidence_and_sampler",
            "independent": continuity_cap is not None,
        },
    }
    return {
        "workflow": workflow_report,
        "evidence_packet": evidence,
        "separation": {
            "evidence_depth_independent": True,
            "mutation_permission_independent": True,
        },
    }


def _resolve_scoped_file(filepath: str, scope_root: str) -> str | None:
    """Resolve a file path and reject traversal, sibling paths, and symlink escapes."""
    raw = urllib.parse.unquote(str(filepath or "").strip())
    if raw.startswith("file://"):
        raw = urllib.parse.urlparse(raw).path
    if not raw:
        return None

    candidate = os.path.expanduser(raw)
    if not os.path.isabs(candidate):
        candidate = os.path.join(scope_root, candidate)
    resolved = os.path.realpath(candidate)
    return resolved if _path_in_scope(resolved, scope_root) else None


def _path_in_scope(chunk_path: str, scope_root: str) -> bool:
    """Return whether an indexed file belongs to the requested repository."""
    if not chunk_path or not scope_root:
        return False

    raw = urllib.parse.unquote(chunk_path.strip())
    if raw.startswith("file://"):
        raw = urllib.parse.urlparse(raw).path
    if not os.path.isabs(raw):
        return False

    file_path = os.path.realpath(raw)
    root = os.path.realpath(scope_root)
    try:
        return os.path.commonpath((file_path, root)) == root
    except ValueError:
        # Different drives on Windows cannot share a common path.
        return False


def _read_scoped_source(
    filepath: str, scope_root: str, *, max_bytes: int | None = None
) -> str:
    """Read through the bound directory handle, never reopen a checked path."""
    from anisguard.core.source_graph import _directory

    if (
        os.name != "posix"
        or not hasattr(os, "O_NOFOLLOW")
        or os.open not in os.supports_dir_fd
    ):
        raise OSError("Safe scoped file handles are unavailable on this platform")
    if _resolve_scoped_file(filepath, scope_root) is None:
        raise OSError("File is outside repository scope")
    root, relative = _scoped_source_relative(filepath, scope_root)

    # _directory opens every absolute root component with O_NOFOLLOW. Each
    # further component is opened relative to that held directory descriptor,
    # so a replaced parent path cannot redirect the final open into a sibling.
    with _directory(root) as root_fd:
        held = _BOUND_ROOT_HANDLES.get(str(root))
        if held is None:
            raise OSError("Repository directory identity is not bound")
        opened, original = os.fstat(root_fd), os.fstat(held)
        if (opened.st_dev, opened.st_ino) != (original.st_dev, original.st_ino):
            raise OSError("Repository directory changed after scope authorization")
        parent_fd = os.dup(root_fd)
        try:
            for part in relative.parts[:-1]:
                child_fd = os.open(
                    part,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=parent_fd,
                )
                os.close(parent_fd)
                parent_fd = child_fd
            return _read_bound_source(parent_fd, relative.parts[-1], max_bytes)
        finally:
            os.close(parent_fd)


def _scoped_source_relative(filepath, scope_root):
    raw = urllib.parse.unquote(str(filepath or "").strip())
    if raw.startswith("file://"):
        parsed = urllib.parse.urlparse(raw)
        if parsed.netloc not in {"", "localhost"}:
            raise OSError("Remote file URI hosts are not supported")
        raw = parsed.path
    root = Path(scope_root)
    candidate = Path(os.path.expanduser(raw))
    if not candidate.is_absolute():
        candidate = root / candidate
    try:
        relative = candidate.relative_to(root)
    except ValueError as exc:
        raise OSError("File is outside repository scope") from exc
    if not relative.parts or ".." in relative.parts:
        raise OSError("File traversal is not allowed")
    return root, relative


def _read_bound_source(parent_fd, filename, max_bytes):
    source_fd = os.open(
        filename,
        os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
        dir_fd=parent_fd,
    )
    try:
        source_stat = os.fstat(source_fd)
        if not stat.S_ISREG(source_stat.st_mode):
            raise OSError("Scoped source must be a regular file")
        if max_bytes is not None and source_stat.st_size > max_bytes:
            raise OSError(f"Scoped source exceeds the {max_bytes}-byte flow read limit")
        with os.fdopen(source_fd, "rb") as source:
            source_fd = -1
            contents = (
                source.read(max_bytes + 1) if max_bytes is not None else source.read()
            )
            if max_bytes is not None and len(contents) > max_bytes:
                raise OSError(
                    f"Scoped source exceeds the {max_bytes}-byte flow read limit"
                )
            decoded = contents.decode("utf-8", errors="ignore")
            return io.StringIO(decoded, newline=None).read()
    finally:
        if source_fd >= 0:
            os.close(source_fd)


_CONTEXT_EXCLUDED_BASENAMES = frozenset(
    {
        "boot_sequence.md",
        "missing_code_sweep.txt",
        "full_build_source_of_truth.txt",
        "workspace_shield_source_of_truth.txt",
        "session_handoff.md",
        "source_of_truth.md",
        "peer_workstation_guide.md",
        "routing_source_of_truth.txt",
        "master_manifest.md",
    }
)

_REPO_MEMORY_BASENAMES = frozenset(
    {
        "core_memory.md",
        "project_genesis.md",
        "episodic_memory.md",
        "archival_memory.md",
        "project_patterns.md",
        "pattern_archive.md",
    }
)


def _context_path_excluded(chunk_path: str) -> bool:
    """Allow three repository tiers and auxiliaries, never local global aliases."""
    raw = urllib.parse.unquote(chunk_path.strip())
    if raw.startswith("file://"):
        raw = urllib.parse.urlparse(raw).path
    normalized = raw.replace("\\", "/").lower()
    if re.search(
        r"(^|/)\.agents/(library|repository-library-control)(/|$)", normalized
    ):
        return True
    basename = os.path.basename(normalized)
    if basename in _CONTEXT_EXCLUDED_BASENAMES:
        return True
    if "/.agents/memory/" in normalized:
        return basename not in _REPO_MEMORY_BASENAMES
    if "/.gemini/config/gem_memory/" in normalized:
        return True
    return False


def _local_chunk_path(chunk_path: str) -> str:
    raw_path = urllib.parse.unquote(chunk_path.strip())
    return (
        urllib.parse.urlparse(raw_path).path
        if raw_path.startswith("file://")
        else raw_path
    )


def _canonical_genesis_path(scope_root: str) -> Path:
    if process_state_root_configured():
        return state_path(scope_root, ".agents/memory/project_genesis.md")
    return Path(scope_root) / ".agents/memory/project_genesis.md"


def _path_allowed_for_scope(chunk_path: str, scope_root: str) -> bool:
    """Allow only curated content inside the active repository."""
    if _context_path_excluded(chunk_path):
        return False
    raw_path = _local_chunk_path(chunk_path)
    candidate = Path(os.path.normpath(raw_path))
    is_genesis = (
        candidate.name.casefold() == "project_genesis.md"
        and "/.agents/memory/" in candidate.as_posix().casefold()
    )
    try:
        if is_genesis and candidate != _canonical_genesis_path(scope_root):
            return False
        if process_state_root_configured():
            layout = storage_layout(scope_root)
            resolved = Path(os.path.realpath(raw_path))
            if resolved.is_relative_to(layout.state_root) or resolved.is_relative_to(
                layout.repo_scope / ".agents"
            ):
                memory_reference(scope_root, resolved)
                return True
        if _path_in_scope(chunk_path, scope_root):
            return True
        memory_reference(scope_root, chunk_path)
    except (StorageLayoutError, OSError, ValueError):
        return False
    return True


def _index_path_for_scope_root(scope_root: str) -> str:
    """Return the repository-owned standalone index path for a scope."""
    root = os.path.realpath(scope_root)
    if process_state_root_configured():
        return str(state_path(root, ".agents/anisguard-index.bin"))
    return os.path.join(root, ".agents", "anisguard-index.bin")


_INDEX_SCHEMA_VERSION = 1
_INDEX_SOURCE_EXTENSIONS = frozenset(
    {
        ".md",
        ".cpp",
        ".h",
        ".hpp",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".py",
        ".json",
        ".toml",
        ".yaml",
        ".yml",
        ".sh",
        ".ps1",
        ".bat",
        ".html",
        ".css",
        ".rs",
        ".go",
        ".java",
        ".cs",
    }
)
_INDEX_SKIP_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        "dist",
        "build",
        "bin",
        "obj",
        "out",
        "target",
        "vendor",
        "venv",
        ".venv",
        "__pycache__",
        "archive",
        ".cache",
        "coverage",
        "release-bundle",
        "test-results",
        "playwright-report",
        "blob-report",
        "logs",
    }
)
_AGENTS_EPHEMERAL_SUBDIRS = frozenset(
    {
        "working",
        "recovery",
        "backups",
        "receipts",
        "experimental-controller",
        "library",
        "repository-library-control",
        "assessment",
        "cache",
        "tmp",
        "logs",
    }
)
_INDEX_REFRESH_LOCK = threading.Lock()


def _index_manifest_path(index_path: str) -> str:
    return index_path + ".manifest.json"


def _keep_fingerprint_dir(root: str, rel_parts: tuple[str, ...], name: str) -> bool:
    if name in _INDEX_SKIP_DIRS or (name.startswith(".") and name != ".agents"):
        return False
    if rel_parts == (".agents",) and name in _AGENTS_EPHEMERAL_SUBDIRS:
        return False
    if rel_parts == ("runtime",) and name in ("releases", "qualifications"):
        return False
    return not _context_path_excluded(os.path.join(root, name) + os.sep)


def _fingerprint_file_stat(
    root: str, rel_parts: tuple[str, ...], name: str
) -> os.stat_result | None:
    if (
        rel_parts
        and rel_parts[0] == ".agents"
        and (
            name.endswith(".manifest.json")
            or name.endswith(".tmp")
            or name.startswith(".anisguard-index-")
        )
    ):
        return None
    if os.path.splitext(name)[1].lower() not in _INDEX_SOURCE_EXTENSIONS:
        return None
    path = os.path.join(root, name)
    if _context_path_excluded(path):
        return None
    try:
        stat = os.stat(path, follow_symlinks=False)
    except OSError:
        return None
    if not os.path.isfile(path) or os.path.islink(path):
        return None
    return stat


def _repository_fingerprint(scope_root: str) -> dict:
    """Cheap metadata fingerprint; file contents are never read here."""
    latest_mtime_ns = 0
    file_count = 0
    total_bytes = 0
    scope_abs = os.path.abspath(scope_root)
    for root, dirs, files in os.walk(scope_abs, followlinks=False):
        rel_root = os.path.relpath(root, scope_abs)
        rel_parts = () if rel_root == "." else tuple(rel_root.split(os.sep))
        dirs[:] = [
            name for name in dirs if _keep_fingerprint_dir(root, rel_parts, name)
        ]
        for name in files:
            stat = _fingerprint_file_stat(root, rel_parts, name)
            if stat is None:
                continue
            file_count += 1
            total_bytes += stat.st_size
            latest_mtime_ns = max(latest_mtime_ns, stat.st_mtime_ns)
    return {
        "file_count": file_count,
        "total_bytes": total_bytes,
        "latest_mtime_ns": latest_mtime_ns,
    }


def _read_index_manifest(index_path: str) -> dict:
    try:
        with open(_index_manifest_path(index_path), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def _write_index_manifest(index_path: str, payload: dict) -> None:
    manifest_path = _index_manifest_path(index_path)
    os.makedirs(os.path.dirname(manifest_path), exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=".anisguard-index-", suffix=".tmp", dir=os.path.dirname(manifest_path)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, manifest_path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _unlink_if_regular(path: str) -> None:
    try:
        if os.path.lexists(path) and not os.path.islink(path):
            os.unlink(path)
    except OSError as exc:
        sys.stderr.write(f"[mcp_server] temp index cleanup skipped for {path}: {exc}\n")


def _cleanup_temp_index_artifacts(temporary_index: str, index_path: str) -> None:
    for candidate in (
        temporary_index,
        temporary_index + ".agbin",
        temporary_index + ".agsem",
    ):
        _unlink_if_regular(candidate)
    parent = os.path.dirname(index_path)
    prefix = os.path.basename(index_path) + "."
    cutoff = time.time() - 3600.0
    try:
        entries = list(os.scandir(parent))
    except OSError:
        return
    for entry in entries:
        name = entry.name
        if not name.startswith(prefix):
            continue
        if not name.endswith((".tmp", ".tmp.agbin", ".tmp.agsem")):
            continue
        try:
            st = entry.stat(follow_symlinks=False)
            if not entry.is_symlink() and st.st_mtime < cutoff:
                os.unlink(entry.path)
        except OSError as exc:
            sys.stderr.write(
                f"[mcp_server] stale temp sweep skipped for {entry.path}: {exc}\n"
            )


def _ensure_index_fresh(scope_root: str, gem_core_path: str) -> tuple[bool, str]:
    """Build a missing/stale repo index atomically before retrieval."""
    index_path = _index_path_for_scope_root(scope_root)
    with _INDEX_REFRESH_LOCK:
        fingerprint = _repository_fingerprint(scope_root)
        engine_mtime_ns = os.stat(gem_core_path).st_mtime_ns
        manifest = _read_index_manifest(index_path)
        expected = {
            "schema": _INDEX_SCHEMA_VERSION,
            "repo_root": os.path.realpath(scope_root),
            "engine_mtime_ns": engine_mtime_ns,
            "fingerprint": fingerprint,
        }

        if os.path.exists(index_path):
            if all(manifest.get(key) == value for key, value in expected.items()):
                return True, "fresh"
            # Adopt a deploy-script-built index when it is newer than every
            # eligible source. This avoids a redundant first-query rebuild.
            if (
                not manifest
                and os.stat(index_path).st_mtime_ns >= fingerprint["latest_mtime_ns"]
            ):
                _write_index_manifest(
                    index_path,
                    {
                        **expected,
                        "built_at": int(time.time()),
                        "adopted_existing_index": True,
                    },
                )
                return True, "fresh"

        os.makedirs(os.path.dirname(index_path), exist_ok=True)
        temporary_index = index_path + f".{os.getpid()}.tmp"
        child_env = os.environ.copy()
        child_env["GEM_CORE_INDEX_PATH"] = temporary_index
        try:
            result = subprocess.run(
                [gem_core_path, "index", scope_root],
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
                cwd=scope_root,
                env=child_env,
            )
            if result.returncode != 0 or not os.path.exists(temporary_index):
                detail = (
                    result.stderr or result.stdout or "unknown indexer error"
                ).strip()
                return False, f"Index refresh failed: {detail[:500]}"
            os.replace(temporary_index, index_path)
            for suffix in (".agbin", ".agsem"):
                tmp_sidecar = temporary_index + suffix
                dst_sidecar = index_path + suffix
                if os.path.isfile(tmp_sidecar) and not os.path.islink(tmp_sidecar):
                    try:
                        os.replace(tmp_sidecar, dst_sidecar)
                    except OSError as exc:
                        sys.stderr.write(
                            f"[mcp_server] sidecar promotion failed for {dst_sidecar}: {exc}\n"
                        )
            _write_index_manifest(
                index_path,
                {
                    **expected,
                    "built_at": int(time.time()),
                    "adopted_existing_index": False,
                },
            )
            return True, "rebuilt"
        except subprocess.TimeoutExpired:
            return (
                False,
                "Index refresh exceeded 120 seconds. Narrow the project scope.",
            )
        except Exception as exc:
            return False, f"Index refresh failed: {exc}"
        finally:
            _cleanup_temp_index_artifacts(temporary_index, index_path)


def _filter_tier2_to_scope(tier2_section: str, scope_root: str) -> str:
    """Keep only Tier-2 outline blocks whose file path is in ``scope_root``."""
    if not tier2_section.strip():
        return ""

    lines = tier2_section.splitlines()
    heading = []
    entries = []
    current = None
    for line in lines:
        if line.startswith("*   **File:**"):
            if current is not None:
                entries.append(current)
            current = [line]
        elif current is None:
            heading.append(line)
        else:
            current.append(line)
    if current is not None:
        entries.append(current)

    kept = []
    for entry in entries:
        marker = entry[0].split("**File:**", 1)[1].strip()
        indexed_path = marker.split(" — ", 1)[0].strip().strip("`")
        if _path_allowed_for_scope(indexed_path, scope_root):
            kept.extend(entry)

    if not kept:
        return ""
    result = heading + kept
    return "\n".join(result).rstrip()


def _render_legacy_focus_blocks(
    blocks: list[tuple[float, str]], query: str, max_per_block: int
) -> list[str]:
    query_tokens = _tokenize(query)
    seen: set[str] = set()
    rendered = []
    for _, block in sorted(blocks, key=lambda item: item[0], reverse=True):
        if block in seen:
            continue
        seen.add(block)
        fence = _CODE_FENCE_RE.search(block)
        if fence:
            start, end = fence.span(1)
            body = _compress_chunk_content(fence.group(1), query_tokens, max_per_block)
            block = block[:start] + body + block[end:]
        rendered.append(block)
    return rendered


def _compress_to_sentences(
    raw_output: str,
    query: str,
    max_per_block: int = 2,
    repo_hint: str | None = None,
    *,
    extractive: bool = True,
) -> str:
    """Full precision RAG pipeline: scope-filter + extractive sentence compression.

    Args:
        raw_output:    Raw stdout from `gem-core format-context`.
        query:         The original search query (for TF-IDF scoring).
        max_per_block: Max sentences to keep per Tier-1 block (default 2).
        repo_hint:     Caller-supplied repo name (e.g. 'my-app'). When None,
                       scope weighting is disabled — all chunks treated equally.
        extractive:   Apply sentence selection and exact-block deduplication.

    Returns:
        A compressed context pyramid, typically 40-70% smaller than raw input.
    """
    if not raw_output or not raw_output.strip():
        return raw_output

    current_scope = _resolve_scope(repo_hint)  # None = no scope preference
    scope_root = _resolve_scope_root(repo_hint)
    if repo_hint and scope_root is None:
        raise ValueError(
            f"Unknown repository scope {repo_hint!r}; provide a repository name "
            "or absolute path that exists under the user's home directory."
        )

    # ── Extract sections ──────────────────────────────────────────────────────
    header_match = _TIER2_SECTION_RE.search(raw_output)
    tier2_section = header_match.group(1) if header_match else ""
    tier1_area = raw_output[: header_match.start()] if header_match else raw_output

    tier1_blocks = _TIER1_BLOCK_RE.findall(tier1_area)
    if not tier1_blocks:
        return _outline_without_focus(
            raw_output, tier2_section, current_scope, scope_root
        )

    parsed_blocks = _parse_legacy_focus_blocks(tier1_blocks, current_scope, scope_root)

    if current_scope and not parsed_blocks:
        return f"[No indexed context found inside repository scope: {current_scope}]"

    rendered_blocks = (
        _render_legacy_focus_blocks(parsed_blocks, query, max_per_block)
        if extractive
        else [block for _, block in parsed_blocks]
    )

    preamble = _legacy_scope_preamble(tier1_area, current_scope)

    parts = [preamble.rstrip()] if preamble.strip() else []
    parts.extend(rendered_blocks)
    if tier2_section.strip():
        scoped_tier2 = (
            _filter_tier2_to_scope(tier2_section, scope_root)
            if current_scope
            else tier2_section.rstrip()
        )
        if scoped_tier2.strip():
            parts.append(scoped_tier2)

    return "\n\n".join(parts)


def _outline_without_focus(raw_output, tier2_section, current_scope, scope_root):
    if current_scope:
        # Medium-relevance searches can legitimately contain Tier-2
        # outlines without a Tier-1 focus block. Preserve scoped outlines.
        scoped_tier2 = _filter_tier2_to_scope(tier2_section, scope_root)
        if scoped_tier2:
            return (
                f"## Local Context Pyramid (Scoped: {current_scope})\n\n{scoped_tier2}"
            )
        # A scoped query must otherwise fail closed; returning raw global
        # text here would bypass the repository isolation boundary.
        return f"[No parseable indexed context inside scope: {current_scope}]"
    # Unscoped internal callers retain the legacy pass-through behavior.
    return raw_output


def _parse_legacy_focus_blocks(tier1_blocks, current_scope, scope_root):
    # ── Parse, scope-weight, and score each Tier-1 block ─────────────────────
    parsed_blocks = []
    for block in tier1_blocks:
        path_match = _PATH_RE.search(block)
        score_match = _SCORE_RE.search(block)

        chunk_path = path_match.group(1).strip() if path_match else ""
        bm25_score = float(score_match.group(1)) if score_match else 0.0

        if _context_path_excluded(chunk_path):
            continue

        # Isolate before ranking or rendering, even when compression is off.
        if current_scope and not _path_allowed_for_scope(chunk_path, scope_root):
            continue
        parsed_blocks.append((bm25_score, block.rstrip("\n")))
    return parsed_blocks


def _legacy_scope_preamble(tier1_area, current_scope):
    # ── Reconstruct output ────────────────────────────────────────────────────
    preamble_match = re.match(r"(.*?(?:### \[Tier 1|\Z))", tier1_area, re.DOTALL)
    preamble = ""
    if preamble_match:
        preamble_end = tier1_area.find("### [Tier 1")
        preamble = tier1_area[:preamble_end] if preamble_end >= 0 else ""

    if current_scope:
        # Drop the global sibling-workspace preamble when scope isolation is on.
        preamble = f"## Local Context Pyramid (Scoped: {current_scope})"
    return preamble


_NATIVE_QUERY_DECOMPOSITION_RE = re.compile(
    r"<untrusted_query_decomposition>\n(\{.*?\})\n"
    r"</untrusted_query_decomposition>",
    re.DOTALL,
)
_NATIVE_EVIDENCE_GAP_RE = re.compile(
    r"<untrusted_evidence_gap_plan>\n(\{.*?\})\n"
    r"</untrusted_evidence_gap_plan>",
    re.DOTALL,
)


def _has_valid_native_query_decomposition(raw_output: str) -> bool:
    """Recognize the generated native plan before bypassing legacy compression."""
    match = _NATIVE_QUERY_DECOMPOSITION_RE.search(raw_output)
    if match is None:
        return False
    try:
        plan = json.loads(match.group(1))
    except json.JSONDecodeError:
        return False
    return (
        plan.get("schema_version") == QUERY_DECOMPOSITION["schema_version"]
        and plan.get("strategy_version") == QUERY_DECOMPOSITION["strategy_version"]
        and plan.get("mode") == QUERY_DECOMPOSITION["mode"]
        and plan.get("query_text_stored") is False
        and plan.get("automatic_memory_promotion") is False
        and plan.get("gap_retrieval_implemented") is True
        and plan.get("question_count") == len(plan.get("questions", []))
    )


def _has_valid_native_evidence_gap_plan(raw_output: str) -> bool:
    """Recognize the generated transient explicit-gap-v1 decision envelope."""
    match = _NATIVE_EVIDENCE_GAP_RE.search(raw_output)
    if match is None:
        return False
    try:
        plan = json.loads(match.group(1))
    except json.JSONDecodeError:
        return False
    return (
        plan.get("schema_version") == EVIDENCE_GAP_PLANNING["schema_version"]
        and plan.get("strategy_version") == EVIDENCE_GAP_PLANNING["strategy_version"]
        and plan.get("mode") == EVIDENCE_GAP_PLANNING["mode"]
        and plan.get("extra_retrieval_count") in {0, 1}
        and plan.get("retrieval_performed") == (plan.get("extra_retrieval_count") == 1)
        and plan.get("query_text_stored") is False
        and plan.get("source_text_stored") is False
        and plan.get("automatic_memory_promotion") is False
        and plan.get("working_frontier_written") is False
        and isinstance(plan.get("stop_reason"), str)
    )


_TRUTHY_ENV = frozenset({"1", "true", "yes", "on"})
_MUTATING_REFERENCE_TOOLS = frozenset(
    {
        "liaison_apply",
        "liaison_reverse",
        "record_repository_library_usage",
        "apply_repository_library_database_restore",
    }
)


def _is_observer_or_read_only() -> bool:
    return any(
        os.environ.get(key, "").strip().lower() in _TRUTHY_ENV
        for key in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY")
    )


def _atomic_write_text_safe(path: str, content: str) -> None:
    target = Path(path)
    if target.is_symlink():
        raise OSError(f"Refusing to overwrite symlinked file: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{target.name}.{uuid.uuid4().hex}.tmp"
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
            handle.write(content.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            # silent-fallback-allow: atomic replace already moved tmp into place
            pass


def update_rag_telemetry(uncompressed_bytes: int, compressed_bytes: int):
    if _is_observer_or_read_only():
        return
    import time

    telemetry_path = os.path.expanduser("~/.anisguard/rag_telemetry.json")
    os.makedirs(os.path.dirname(telemetry_path), exist_ok=True)

    data = {
        "total_queries": 0,
        "total_uncompressed_bytes": 0,
        "total_compressed_bytes": 0,
        "total_saved_bytes": 0,
        "total_saved_tokens": 0,
    }

    for _ in range(5):
        try:
            if os.path.exists(telemetry_path) and not os.path.islink(telemetry_path):
                with open(telemetry_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            break
        except (OSError, ValueError) as exc:
            logging.getLogger("anisguard.mcp_server").debug(
                "Telemetry read retry: %s", exc
            )
            time.sleep(0.05)

    data["total_queries"] += 1
    data["total_uncompressed_bytes"] += uncompressed_bytes
    data["total_compressed_bytes"] += compressed_bytes
    saved_bytes = max(
        0, data["total_uncompressed_bytes"] - data["total_compressed_bytes"]
    )
    data["total_saved_bytes"] = saved_bytes
    data["total_saved_tokens"] = saved_bytes // 4

    for _ in range(5):
        try:
            _atomic_write_text_safe(telemetry_path, json.dumps(data, indent=4))
            break
        except OSError as exc:
            logging.getLogger("anisguard.mcp_server").debug(
                "Telemetry write retry: %s", exc
            )
            time.sleep(0.05)


_WORK_JOURNAL_MAX_BYTES = 4096
_SAFE_JOURNAL_LINE_RE = re.compile(
    r"^- \*\*(?:Tool|Librarian) Event \[[^\]]+\]\*\*: .+$"
)


def _append_work_journal(name: str, scope_root: str, journal_path: str | None = None):
    """Record bounded tool metadata without prompts, arguments, or file text."""
    if _is_observer_or_read_only():
        return
    import time

    if not scope_root or not os.path.isdir(scope_root):
        return

    if journal_path is None:
        journal_path = os.path.join(
            scope_root,
            ".agents",
            "memory",
            "work_journal.md",
        )

    scope = os.path.basename(scope_root)
    safe_name = re.sub(r"[^a-zA-Z0-9_.-]", "", str(name))[:48] or "unknown"
    safe_scope = re.sub(r"[^a-zA-Z0-9_.-]", "", scope)[:64] or "none"
    event = (
        f"- **Tool Event [{time.strftime('%Y-%m-%d %H:%M:%S')}]**: "
        f"name={safe_name}; scope={safe_scope}"
    )

    os.makedirs(os.path.dirname(journal_path), exist_ok=True)
    existing = []
    try:
        with open(journal_path, "r", encoding="utf-8", errors="ignore") as f:
            existing = [
                line.rstrip("\n")
                for line in f
                if _SAFE_JOURNAL_LINE_RE.match(line.rstrip("\n"))
            ]
    except FileNotFoundError:
        # silent-fallback-allow: first work journal entry creates the file
        pass

    lines = existing + [event]
    header = "# Bounded Work Journal\n\n"
    while (
        lines
        and len((header + "\n".join(lines) + "\n").encode("utf-8"))
        > _WORK_JOURNAL_MAX_BYTES
    ):
        lines.pop(0)
    _atomic_write_text_safe(journal_path, header + "\n".join(lines) + "\n")


_LIAISON_ACTIONS = ("inspect", "preview", "apply", "reverse")
_LIAISON_PACKET_MAX_BYTES = 64 * 1024


def _liaison_tools() -> list[Tool]:
    descriptions = {
        "inspect": (
            "Read scoped work or peer messages. Use list_handoffs and read_handoff "
            "to browse the shared board. No host wakeup."
        ),
        "preview": "Preview one scoped liaison operation without changing task state.",
        "apply": (
            "Apply an exact preview or post or acknowledge a peer handoff. "
            "Caller labels are attestations."
        ),
        "reverse": "Reverse a drift-bound liaison receipt with preserved recovery.",
    }
    request_descriptions = {
        "inspect": (
            'Strict JSON envelope with matching repo_scope and action="inspect" '
            "(<=65536 UTF-8 bytes). Omit operation for task-board inspection "
            "(optional: session_id, task_id, limit 1..32, after_event, "
            'include_contract:true), or set operation="list_handoffs" '
            '(to_client, status, limit 1..32, before) or operation="read_handoff" '
            '(handoff_id:"latest"|<id>, to_client, offset, limit_bytes).'
        ),
        "preview": (
            'Strict JSON envelope with matching repo_scope, action="preview", '
            "and request object (task operation or post_handoff; <=65536 UTF-8 bytes)."
        ),
        "apply": (
            'Strict JSON envelope with matching repo_scope, action="apply", '
            "and either preview+preview_ack (task or post_handoff) or request "
            "(acknowledge_handoff; <=65536 UTF-8 bytes)."
        ),
        "reverse": (
            'Strict JSON envelope with matching repo_scope, action="reverse", '
            "and receipt_id (<=65536 UTF-8 bytes)."
        ),
    }
    return [
        Tool(
            name=f"liaison_{action}",
            description=descriptions[action],
            annotations={"readOnlyHint": action in {"inspect", "preview"}},
            inputSchema={
                "type": "object",
                "properties": {
                    "repo_scope": {"type": "string"},
                    "request_json": {
                        "type": "string",
                        "minLength": 2,
                        "maxLength": _LIAISON_PACKET_MAX_BYTES,
                        "description": request_descriptions[action],
                    },
                },
                "required": ["repo_scope", "request_json"],
                "additionalProperties": False,
            },
        )
        for action in _LIAISON_ACTIONS
    ]


def _liaison_error(scope_root: str, reason: str, *, state: str = "refused") -> str:
    return json.dumps(
        {
            "packet_kind": "bounded_repository_liaison",
            "repo_scope": scope_root,
            "success": False,
            "state": state,
            "error": reason,
            "is_memory_tier": False,
            "durable_memory_written": False,
            "host_wakeup_available": False,
        },
        separators=(",", ":"),
    )


def _liaison_envelope(name: str, arguments: dict, scope_root: str) -> dict:
    """Decode one bounded strict JSON request and bind its scope and action."""
    request_json = arguments.get("request_json")
    if not isinstance(request_json, str):
        raise ValueError("invalid_bounded_request_json")
    try:
        request_bytes = request_json.encode("utf-8")
    except UnicodeError as exc:
        raise ValueError("invalid_bounded_request_json") from exc
    if not 2 <= len(request_bytes) <= _LIAISON_PACKET_MAX_BYTES:
        raise ValueError("invalid_bounded_request_json")

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def reject_constant(_value):
        raise ValueError("non-finite JSON number")

    try:
        envelope = json.loads(
            request_json,
            object_pairs_hook=unique_object,
            parse_constant=reject_constant,
        )
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError("invalid_strict_request_json") from exc
    if (
        not isinstance(envelope, dict)
        or envelope.get("repo_scope") != scope_root
        or envelope.get("action") != name[8:]
    ):
        raise ValueError("inner_scope_or_action_mismatch")
    return envelope


def _liaison_output(name: str, arguments: dict, scope_root: str) -> str:
    try:
        envelope = _liaison_envelope(name, arguments, scope_root)
    except ValueError as exc:
        return _liaison_error(scope_root, str(exc))
    module_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "liaison.py")
    if not os.path.isfile(module_path) or os.path.islink(module_path):
        return _liaison_error(
            scope_root, "liaison_module_unavailable", state="unavailable"
        )
    try:
        spec = importlib.util.spec_from_file_location(
            "anisguard_liaison_module", module_path
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except (ImportError, OSError, SyntaxError):
        return _liaison_error(
            scope_root, "liaison_dependency_unavailable", state="unavailable"
        )
    try:
        result = module.dispatch(scope_root, envelope)
    except module.LiaisonError:
        return _liaison_error(scope_root, "liaison_request_refused")
    output = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    if (
        len(output.encode("utf-8")) > _LIAISON_PACKET_MAX_BYTES
        or result.get("packet_kind") != "bounded_repository_liaison"
        or result.get("repo_scope") != scope_root
    ):
        return _liaison_error(
            scope_root, "liaison_packet_validation_failed", state="unavailable"
        )
    return output


_PINNED_DISCOVER_TOOLS = (
    "query_memory",
    "begin_session",
    "execute_context_flow",
)
_NATIVE_ONLY_PINNED_DISCOVER_TOOLS = (
    "record_memory_checkpoint",
    "get_memory_status",
)


def _discover_meta_tools() -> list[Tool]:
    return [
        Tool(
            name="discover_anisguard_tools",
            description=(
                "Progressive tool discovery: search AnisGuard's full tool catalog by "
                "keyword or category and retrieve only the exact matching schemas on demand."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "maxLength": 256},
                    "category": {
                        "type": "string",
                        "enum": [
                            "all",
                            "memory",
                            "global",
                            "hela",
                            "library",
                            "liaison",
                            "settings",
                            "workflow",
                            "product",
                        ],
                        "default": "all",
                    },
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 12,
                        "default": 5,
                    },
                    "include_schema": {"type": "boolean", "default": True},
                },
            },
        ),
        Tool(
            name="invoke_anisguard_tool",
            description=(
                "Invoke any tool discovered via discover_anisguard_tools using its exact "
                "tool_name and arguments object under the same repository scope guards."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "tool_name": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 64,
                        "pattern": "^[a-z][a-z0-9_]{1,63}$",
                    },
                    "arguments": {"type": "object"},
                },
                "required": ["tool_name", "arguments"],
            },
        ),
    ]


def _classify_tool_category(name: str) -> str:
    if name in {
        "query_memory",
        "record_memory_checkpoint",
        "get_memory_status",
        "begin_session",
    }:
        return "memory"
    for prefix, cat in (
        ("global", "global"),
        ("hela", "hela"),
        ("liaison", "liaison"),
        ("settings", "settings"),
        ("product_", "product"),
    ):
        if prefix in name:
            return cat
    if name in {
        "execute_context_flow",
        "get_workflow_profile",
        "recommend_turn_capabilities",
    }:
        return "workflow"
    return "library"


_BACKGROUND_PLUMBING_TOOLS = frozenset(
    {
        "begin_session",
        "get_memory_status",
        "get_workflow_profile",
        "get_global_context",
        "record_repository_library_usage",
        "recommend_turn_capabilities",
    }
)
_AGENT_RAG_TOOLS = frozenset(
    {
        "query_memory",
        "record_memory_checkpoint",
        "execute_context_flow",
        "query_global_memory",
        "read_file_chunk",
        "get_file_skeleton",
        "query_relationships",
        "query_repository_library",
    }
)
_DISCOVER_WORKFLOW_GUIDE = {
    "auto_hooks": (
        "IDE hooks automatically inject Turn-1 briefings, Turn-2+ deltas, and capture "
        "PostToolUse/PreCompact learning; skip redundant begin_session when startup "
        "context already arrived."
    ),
    "agent_rag_door": (
        "Use query_memory, execute_context_flow, and record_memory_checkpoint directly; "
        "use discover_anisguard_tools + invoke_anisguard_tool for any other catalog tool."
    ),
    "console_and_skills_door": (
        "Human Console UI, stacked skills (search_skill_vault / load_vault_skill), and "
        "domain-collapsed admin inspection (console_admin_router) live on the companion "
        "anisguard_console MCP server."
    ),
    "nuance_toggles": (
        "Toggle harvested capabilities via ANISGUARD_INTENT_POLARITY=1|0, "
        "ANISGUARD_CROSS_LAYER_PACK=1|0, ANISGUARD_NEGATIVE_INVARIANTS=1|0, "
        "ANISGUARD_SEQUENTIAL_PREDICTOR=shadow|on|off."
    ),
}


def _classify_tool_door(name: str) -> str:
    if name in _BACKGROUND_PLUMBING_TOOLS:
        return "background_plumbing"
    if name in _AGENT_RAG_TOOLS:
        return "agent_rag"
    return "console_admin"


def _score_discover_tool(
    tool: Tool, cat: str, door: str, query_lower: str, terms: list[str]
) -> int:
    if not terms or query_lower in {"help", "guide"}:
        return 1
    desc_lower = (tool.description or "").lower()
    name_lower = tool.name.lower()
    score = 25 if name_lower == query_lower else 0
    for term in terms:
        score += (
            (6 if term in name_lower else 0)
            + (4 if term in cat else 0)
            + (3 if term in door else 0)
            + (2 if term in desc_lower else 0)
        )
    return score


def _discover_tools_payload(arguments: dict) -> str:
    query = str(arguments.get("query") or "").strip()[:256]
    category = str(arguments.get("category") or "all").strip().lower()
    raw_limit = arguments.get("limit", 5)
    parsed_limit = (
        raw_limit
        if isinstance(raw_limit, int)
        and not isinstance(raw_limit, bool)
        and raw_limit > 0
        else 5
    )
    limit = max(1, min(12, parsed_limit))
    include_schema = arguments.get("include_schema", True) is not False
    q_lower = query.lower()
    terms = list(re.findall(r"[a-z0-9_]{2,}", q_lower))
    full_tools = get_registered_tools(profile="full")
    cats: dict[str, int] = {}
    doors: dict[str, int] = {}
    scored: list[tuple[int, str, dict]] = []
    for tool in full_tools:
        cat = _classify_tool_category(tool.name)
        door = _classify_tool_door(tool.name)
        cats[cat] = cats.get(cat, 0) + 1
        doors[door] = doors.get(door, 0) + 1
        if category != "all" and cat != category:
            continue
        score = _score_discover_tool(tool, cat, door, q_lower, terms)
        if score <= 0:
            continue
        entry = (
            {
                "category": cat,
                "door": door,
                "score": score,
                "tool": tool.model_dump(exclude_none=True, by_alias=True),
            }
            if include_schema
            else {
                "name": tool.name,
                "category": cat,
                "door": door,
                "score": score,
                "description": tool.description or "",
            }
        )
        scored.append((score, tool.name, entry))
    scored.sort(key=lambda item: (-item[0], item[1]))
    matched = [item[2] for item in scored[:limit]]
    return json.dumps(
        {
            "success": True,
            "implementation": PYTHON_REFERENCE_IMPLEMENTATION,
            "profile": "discover",
            "total_catalog_tools": len(full_tools),
            "query": query,
            "category": category,
            "returned_count": len(matched),
            "categories": dict(sorted(cats.items())),
            "door_counts": dict(sorted(doors.items())),
            "workflow_guide": _DISCOVER_WORKFLOW_GUIDE,
            "pinned_tools": list(_PINNED_DISCOVER_TOOLS),
            "native_only_pinned_tools": list(_NATIVE_ONLY_PINNED_DISCOVER_TOOLS),
            "usage": (
                "Call invoke_anisguard_tool(tool_name=<name>, arguments={...}) for any "
                "tool returned below. Full 38-tool native catalog lives in `gem-core mcp`."
            ),
            "tools": matched,
        },
        ensure_ascii=False,
    )


def get_registered_tools(
    compact: bool | None = None, profile: str | None = None
) -> list[Tool]:
    """Return all registered MCP tools, optionally applying lossless schema minification."""
    tools = (
        [
            Tool(
                name="begin_session",
                description=(
                    "Read the repository capability card, Genesis and validated workflow "
                    "settings in the Python reference gateway. Native memory health "
                    "and conversation sampling are explicitly unavailable here."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "repo_scope": {"type": "string"},
                        "current_request": {"type": "string", "maxLength": 32768},
                        "current_conversation_id": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 256,
                            "pattern": "^[A-Za-z0-9_./:-]+$",
                        },
                        "current_turn_id": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 256,
                            "pattern": "^[A-Za-z0-9_./:-]+$",
                        },
                        "parent_conversation_id": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 256,
                            "pattern": "^[A-Za-z0-9_./:-]+$",
                        },
                        "ancestor_conversation_ids": {
                            "type": "array",
                            "maxItems": 16,
                            "items": {
                                "type": "string",
                                "minLength": 1,
                                "maxLength": 256,
                                "pattern": "^[A-Za-z0-9_./:-]+$",
                            },
                        },
                        "history_review": {"type": "boolean"},
                        "response_mode": {
                            "type": "string",
                            "enum": ["compact", "full"],
                            "default": "compact",
                        },
                        "session_overrides": {"type": "object"},
                    },
                    "required": ["repo_scope"],
                    "additionalProperties": False,
                },
                annotations={"readOnlyHint": True},
            ),
            Tool(
                name="query_memory",
                description=(
                    "Retrieve a bounded preliminary evidence packet, or one extra "
                    "caller-attested unresolved-gap branch tied to that preliminary "
                    "query. Semantic sufficiency is never inferred."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "The search query or keyword phrase.",
                        },
                        "tier": {
                            "type": "string",
                            "enum": [
                                "all",
                                "core",
                                "episodic",
                                "archival",
                                "genesis",
                                "source",
                            ],
                            "default": "all",
                            "description": "Repository temporal memory, stable Genesis foundation, or source.",
                        },
                        "archival_only": {
                            "type": "boolean",
                            "description": "Only search archival memory.",
                        },
                        "retrieval_mode": {
                            "type": "string",
                            "enum": ["adaptive", "lexical", "associative"],
                            "description": (
                                "Retrieval path mode matching native gem-core "
                                "(adaptive, lexical, or associative)."
                            ),
                        },
                        "response_mode": {
                            "type": "string",
                            "enum": ["compact", "full"],
                            "default": "compact",
                            "description": "Response detail mode (compact or full).",
                        },
                        "repo_scope": {
                            "type": "string",
                            "description": (
                                "Required repository scope for safe retrieval. Use "
                                "the repository name (e.g. 'workspace-shield') or "
                                "its absolute path. Foreign repository files are "
                                "excluded; unknown scopes fail closed."
                            ),
                        },
                        "detail_level": {
                            "type": "string",
                            "enum": ["low", "balanced", "high"],
                            "description": (
                                "Adjusts extractive compression depth. Use 'low' "
                                "for fast/cheap models like 1.5 Flash. Use 'high' "
                                "for deep reasoning models like 1.5 Pro. Defaults "
                                "to 'balanced'."
                            ),
                        },
                        "preliminary_query_id": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 64,
                            "description": (
                                "Stable marker returned by the preliminary gap plan; "
                                "provide it only with every other gap field."
                            ),
                        },
                        "gap_source_question_id": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 64,
                            "description": (
                                "Preliminary question whose evidence remains "
                                "explicitly insufficient."
                            ),
                        },
                        "gap_query": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 500,
                            "description": (
                                "Caller-supplied missing-information query; "
                                "AnisGuard does not invent it."
                            ),
                        },
                        "gap_reason": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 500,
                            "description": (
                                "Caller attestation explaining the unresolved "
                                "information gap."
                            ),
                        },
                        "gap_cycle": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 12,
                            "description": (
                                "Caller-supplied cycle ordinal validated per call "
                                "against the active provisional profile cap."
                            ),
                        },
                    },
                    "required": ["query", "repo_scope"],
                },
            ),
            Tool(
                name="read_file_chunk",
                description=(
                    "Read a specific line range from a workspace file "
                    "(max 100 lines per call)."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "filepath": {
                            "type": "string",
                            "description": (
                                "Absolute or repository-relative path to the file."
                            ),
                        },
                        "repo_scope": {
                            "type": "string",
                            "description": (
                                "Required scope; it must match this MCP server's "
                                "configured repository."
                            ),
                        },
                        "start_line": {
                            "type": "integer",
                            "description": "1-indexed starting line number.",
                        },
                        "end_line": {
                            "type": "integer",
                            "description": "1-indexed ending line number.",
                        },
                        "focus_keywords": {
                            "type": "string",
                            "description": (
                                "Optional keywords to use for semantic extraction "
                                "if chunk exceeds 50 lines."
                            ),
                        },
                    },
                    "required": ["filepath", "start_line", "end_line", "repo_scope"],
                },
            ),
            Tool(
                name="get_file_skeleton",
                description=(
                    "Get structural AST/regex skeleton of a source file "
                    "(classes, signatures, docstrings only)."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "filepath": {
                            "type": "string",
                            "description": (
                                "Absolute or repository-relative path to source file."
                            ),
                        },
                        "repo_scope": {
                            "type": "string",
                            "description": (
                                "Required scope; it must match this MCP server's "
                                "configured repository."
                            ),
                        },
                    },
                    "required": ["filepath", "repo_scope"],
                },
            ),
            Tool(
                name="get_workflow_profile",
                description=(
                    "Report the validated repository workflow profile and the "
                    "independent local evidence-packet budget. This read-only "
                    "tool does not expand permissions."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "repo_scope": {
                            "type": "string",
                            "description": (
                                "Required scope; it must match this MCP server's "
                                "configured repository."
                            ),
                        }
                    },
                    "required": ["repo_scope"],
                },
            ),
        ]
        + [Tool(**context_flow.FLOW_TOOL_DEFINITION)]
        + _liaison_tools()
        + [Tool(**definition) for definition in _library_tool_definitions()]
    )
    use_compact = (
        compact
        if compact is not None
        else (
            os.environ.get("ANISGUARD_COMPACT_SCHEMAS", "").lower()
            in ("1", "true", "yes")
        )
    )
    if use_compact:
        tools = [
            Tool(
                **context_flow.compress_tool_schema(
                    tool.model_dump(exclude_none=True, by_alias=True)
                )
            )
            for tool in tools
        ]
    active_profile = (
        (
            profile
            if profile is not None
            else os.environ.get("ANISGUARD_MCP_PROFILE", "discover")
        )
        .strip()
        .lower()
    )
    if active_profile not in ("full", "all"):
        by_name = {tool.name: tool for tool in tools}
        missing = [n for n in _PINNED_DISCOVER_TOOLS if n not in by_name]
        if missing:
            raise RuntimeError(
                f"Pinned discover MCP tools missing from catalog: {', '.join(missing)}"
            )
        pinned = [by_name[n] for n in _PINNED_DISCOVER_TOOLS]
        return pinned + _discover_meta_tools()
    return tools


async def list_tools() -> list[Tool]:
    return get_registered_tools()


def _query_gap_values(arguments: dict) -> tuple[dict, str | None]:
    """Validate gateway input types; native code owns gap-plan consistency."""
    gap_values = {
        "preliminary_query_id": arguments.get("preliminary_query_id"),
        "gap_source_question_id": arguments.get("gap_source_question_id"),
        "gap_query": arguments.get("gap_query"),
        "gap_reason": arguments.get("gap_reason"),
        "gap_cycle": arguments.get("gap_cycle"),
    }
    for field in (
        "preliminary_query_id",
        "gap_source_question_id",
        "gap_query",
        "gap_reason",
    ):
        value = gap_values[field]
        if value is not None and not isinstance(value, str):
            return gap_values, f"{field} must be a string."
    gap_cycle = gap_values["gap_cycle"]
    if gap_cycle is not None and (
        isinstance(gap_cycle, bool) or not isinstance(gap_cycle, int)
    ):
        return gap_values, "gap_cycle must be an integer."
    gap_query = gap_values["gap_query"]
    if gap_query is not None:
        gap_valid, gap_query_or_reason = _sanitize_query_input(gap_query)
        if not gap_valid:
            return gap_values, f"gap_query {gap_query_or_reason}"
        gap_values["gap_query"] = gap_query_or_reason
    gap_reason = gap_values["gap_reason"]
    if gap_reason is not None:
        gap_reason = gap_reason.strip()
        if (
            not gap_reason
            or len(gap_reason) > 500
            or any(
                ord(character) < 32 and character not in "\t\n\r"
                for character in gap_reason
            )
        ):
            return gap_values, "gap_reason must contain 1 to 500 safe characters."
        gap_values["gap_reason"] = gap_reason
    return gap_values, None


def _native_query_argv(gem_core_path, clean_query, archival_only, gap_values, tier):
    args = [gem_core_path, "format-context"]
    if archival_only:
        args.append("--archival")
    elif tier != "all":
        args.extend(["--tier", tier])
    option_names = {
        "preliminary_query_id": "--preliminary-query-id",
        "gap_source_question_id": "--gap-source-question-id",
        "gap_query": "--gap-query",
        "gap_reason": "--gap-reason",
        "gap_cycle": "--gap-cycle",
    }
    for field, option in option_names.items():
        value = gap_values[field]
        if value is not None:
            args.extend([option, str(value)])
    args.append(clean_query)
    return args


def _run_native_query(
    scope_root: str,
    clean_query: str,
    archival_only: bool,
    gap_values: dict,
    tier: str = "all",
) -> tuple[bool, str]:
    """Prepare the scoped index and preserve native invocation error reporting."""
    base_name = "gem-core.exe" if os.name == "nt" else "gem-core"
    backend_root = os.path.dirname(os.path.abspath(__file__))
    gem_core_path = os.path.join(backend_root, base_name)
    index_path = _index_path_for_scope_root(scope_root)
    if not os.path.exists(gem_core_path):
        return False, (
            f"gem-core not found at {gem_core_path}. Please compile it first."
        )
    read_only = _is_observer_or_read_only()
    memory_tier_only = archival_only or tier in {
        "core",
        "episodic",
        "archival",
        "genesis",
    }
    if memory_tier_only:
        # Exact memory tiers use the native transient snapshot and never depend
        # on unrelated source readability or a writable source index.
        index_state = "transient_memory_snapshot"
    elif read_only:
        # The trusted native child builds a source-guarded in-memory index.
        # Never adopt, refresh or write a connected repository's Python index.
        index_state = "transient_read_only"
    else:
        index_ready, index_state = _ensure_index_fresh(scope_root, gem_core_path)
        if not index_ready:
            return False, index_state

    args = _native_query_argv(
        gem_core_path, clean_query, archival_only, gap_values, tier
    )

    try:
        child_env = os.environ.copy()
        child_env["GEM_CORE_INDEX_PATH"] = index_path
        res = subprocess.run(
            args,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
            cwd=scope_root,
            env=child_env,
        )
        raw_output = res.stdout or ""
        if res.returncode != 0:
            detail = (res.stderr or raw_output or "native query failed").strip()
            return False, f"Native query failed: {detail[:500]}"
        if not raw_output.strip():
            detail = (res.stderr or "native query returned no evidence").strip()
            return False, detail[:500]
        if index_state == "rebuilt":
            raw_output = (
                "[AnisGuard refreshed a stale repository index.]\n" + raw_output
            )
    except subprocess.TimeoutExpired:
        return False, (
            f"[TIMEOUT] Search query '{clean_query}' exceeded 30s — "
            "gem-core index may be missing."
        )
    except OSError as exc:
        return False, f"Could not run the native query: {exc}"
    return True, raw_output


def _compress_query_output(
    raw_output: str,
    clean_query: str,
    detail_level: str,
    scope_root: str,
    *,
    extractive: bool = True,
) -> str:
    # Native structural-v1 output is already scoped and bounded. The legacy
    # compressor remains only for older compatible native executables.
    try:
        if not (
            _has_valid_native_query_decomposition(raw_output)
            and _has_valid_native_evidence_gap_plan(raw_output)
        ):
            if detail_level == "low":
                max_sentences = 1
            elif detail_level == "high":
                max_sentences = 4
            else:
                max_sentences = 2
            raw_output = _compress_to_sentences(
                raw_output,
                clean_query,
                max_per_block=max_sentences,
                repo_hint=scope_root,
                extractive=extractive,
            )
    except Exception as compress_err:
        return f"Error: Could not prepare scoped query evidence: {compress_err}"
    return raw_output


_NATIVE_EVIDENCE_SELECTION_RE = re.compile(
    r"<untrusted_evidence_selection>\n(\{.*?\})\n</untrusted_evidence_selection>",
    re.DOTALL,
)


def _query_evidence_selection(
    clean_query: str, runtime_profile: dict, raw_output: str, gap_values: dict
) -> dict:
    """A transient structural policy, independent of retrieval mode and learning.

    Expansion is planned from an already validated native caller-gap receipt;
    it never claims an earlier packet or cross-call sequence was observed.
    """
    ceiling_packet = runtime_profile["evidence_packet"]
    mode = ceiling_packet["selection"]["mode"]
    ceiling = next(
        i
        for i, p in enumerate(EVIDENCE_PACKET_PROFILES)
        if p["id"] == ceiling_packet["profile"]["id"]
    )
    initial = ceiling
    reason = "pinned_exact_generated_band"
    ordinal = 0
    if mode == "auto":
        lower = clean_query.lower()
        match = _NATIVE_QUERY_DECOMPOSITION_RE.search(raw_output)
        plan = (
            json.loads(match.group(1))
            if match and _has_valid_native_query_decomposition(raw_output)
            else {}
        )
        segments = re.split(r"[;\n]|\?(?=.*\?)", clean_query)
        explicit_count = plan.get(
            "candidate_questions",
            len({segment.strip() for segment in segments if segment.strip()}),
        )
        multiple = (
            plan.get("branching_applicable", explicit_count > 1) and explicit_count > 1
        )
        initial = 0
        reason = "compact_default_uses_saver_band"
        if re.search(r"[a-z0-9_./\\-]+\.[a-z][a-z0-9]*:[0-9]+", lower) or (
            not multiple
            and re.search(
                r"\b(focused|narrow|single function|one function|exact locator)\b",
                lower,
            )
        ):
            reason = "exact_locator_or_focused_query"
        elif multiple:
            initial, reason = 1, "multiple_explicit_questions"
        elif re.search(
            r"\b(investigate|investigation|research|audit|comprehensive|repository-wide|system-wide)\b",
            lower,
        ):
            initial, reason = 2, "explicit_broad_investigation"
        initial = min(initial, ceiling)
        gap_match = _NATIVE_EVIDENCE_GAP_RE.search(raw_output)
        gap = (
            json.loads(gap_match.group(1))
            if gap_match and _has_valid_native_evidence_gap_plan(raw_output)
            else {}
        )
        caller_cycle = gap_values.get("gap_cycle")
        if (
            gap.get("retrieval_performed") is True
            and gap.get("status") == "opened"
            and all(
                gap_values.get(key)
                for key in (
                    "preliminary_query_id",
                    "gap_source_question_id",
                    "gap_query",
                    "gap_reason",
                )
            )
            and isinstance(caller_cycle, int)
            and not isinstance(caller_cycle, bool)
            and isinstance(gap.get("maximum_gap_cycles"), int)
            and not isinstance(gap.get("maximum_gap_cycles"), bool)
            and gap.get("maximum_gap_cycles")
            == runtime_profile["workflow"]["evidence_gap_planning"]["maximum_cycles"]
            and 1 <= caller_cycle <= gap["maximum_gap_cycles"]
            and gap.get("requested_gap_cycle") == caller_cycle
            and gap.get("preliminary_query_id") == gap_values["preliminary_query_id"]
            and gap.get("gap_source_question_id")
            == gap_values["gap_source_question_id"]
        ):
            ordinal = caller_cycle
    selected = EVIDENCE_PACKET_PROFILES[min(ceiling, initial + ordinal)]
    return {
        "schema_version": 1,
        "strategy_version": EVIDENCE_SELECTION_STRATEGY_VERSION,
        "status": "provisional",
        "mode": mode,
        "reason": reason,
        "ceiling_band": ceiling_packet["profile"]["id"],
        "ceiling_max_bytes": ceiling_packet["max_bytes"],
        "initial_band": EVIDENCE_PACKET_PROFILES[initial]["id"],
        "selected_band": selected["id"],
        "selected_max_bytes": selected["max_bytes"],
        "caller_gap_ordinal": ordinal,
        "gap_selection": "stateless_initial_band_plus_valid_caller_ordinal",
        "previous_packet_observed": False,
        "cross_call_sequence_enforced": False,
        "semantic_sufficiency_inferred": False,
        "query_text_stored": False,
        "automatic_memory_promotion": False,
        "enforcement": "python_reference_output_cap",
    }


def _query_memory_output(
    arguments: dict,
    scope_root: str,
    *,
    compression: str = "hybrid",
    limit_report: _ToolOutputLimit | None = None,
) -> str:
    is_valid, clean_query = _sanitize_query_input(arguments.get("query", ""))
    if not is_valid:
        return f"Error: {clean_query}"
    gap_values, gap_error = _query_gap_values(arguments)
    if gap_error:
        return f"Error: {gap_error}"
    try:
        runtime_profile = _repository_runtime_profile(scope_root)
    except (ValueError, workflow_profiles.WorkflowConfigError) as exc:
        return f"Error: {exc}"
    tier = arguments.get("tier", "all")
    if not isinstance(tier, str) or tier not in {
        "all",
        "core",
        "episodic",
        "archival",
        "genesis",
        "source",
    }:
        return "Error: unsupported repository memory tier."
    archival_only = arguments.get("archival_only", False)
    opt_error = _validate_query_memory_options(arguments, tier)
    if opt_error is not None:
        return opt_error
    if tier == "all":
        index_ready, raw_output = _run_native_query(
            scope_root, clean_query, archival_only, gap_values
        )
    else:
        index_ready, raw_output = _run_native_query(
            scope_root, clean_query, archival_only, gap_values, tier=tier
        )
    if not index_ready or raw_output.lstrip().startswith(
        ("Error:", "[ERROR", "[TIMEOUT]")
    ):
        return f"Error: {raw_output}"

    uncompressed_len = len(raw_output)
    raw_output = _compress_query_output(
        raw_output,
        clean_query,
        arguments.get("detail_level", "balanced"),
        scope_root,
        extractive=compression in {"hybrid", "extractive"},
    )
    if raw_output.startswith("Error:"):
        return raw_output
    selection = _query_evidence_selection(
        clean_query, runtime_profile, raw_output, gap_values
    )
    raw_output = _NATIVE_EVIDENCE_SELECTION_RE.sub("", raw_output).lstrip()
    raw_output = (
        "<untrusted_evidence_selection>\n"
        + json.dumps(selection, separators=(",", ":"))
        + "\n</untrusted_evidence_selection>\n"
        + raw_output
    )
    evidence_limit = int(selection["selected_max_bytes"])
    out_valid, out_payload_or_error = _validate_tool_output(
        raw_output,
        max_outbound_len=evidence_limit,
        fold_code=compression in {"hybrid", "skeleton"}
        and not context_flow.has_source_locators(raw_output),
        limit_report=limit_report,
    )
    if not out_valid:
        return f"Error: {out_payload_or_error}"
    update_rag_telemetry(uncompressed_len, len(out_payload_or_error))
    return out_payload_or_error


def _validate_query_memory_options(arguments: dict, tier: str) -> str | None:
    archival_only = arguments.get("archival_only", False)
    if archival_only and tier not in {"all", "archival"}:
        return "Error: archival_only conflicts with the explicit repository tier."
    retrieval_mode = arguments.get("retrieval_mode")
    if retrieval_mode is not None and retrieval_mode not in {
        "adaptive",
        "lexical",
        "associative",
    }:
        return "Error: retrieval_mode must be adaptive, lexical, or associative."
    if arguments.get("response_mode", "compact") not in {"compact", "full"}:
        return "Error: response_mode must be compact or full."
    return None


def _semantic_file_chunk(
    target_lines: list[str],
    filepath: str,
    start_line: int,
    end_line: int,
    focus_keywords: str,
) -> str:
    keywords = [k.lower() for k in focus_keywords.split()]
    scored_lines = []
    pattern = re.compile(
        r"^(?:export\s+)?(?:async\s+)?(?:class|struct|interface|"
        r"function|def|fn|const|let|var)\s+[a-zA-Z0-9_]+\b[^{;]*",
        re.MULTILINE,
    )
    for i, line in enumerate(target_lines):
        real_line_num = start_line + i
        score = 0
        lower_line = line.lower()
        for keyword in keywords:
            if keyword in lower_line:
                score += 1
        if pattern.search(line):
            score += 100  # Force retention of structural elements
        scored_lines.append((real_line_num, line, score))

    # Keep the best 50 scores, then restore ascending line order.
    top_lines = sorted(scored_lines, key=lambda x: x[2], reverse=True)[:50]
    top_lines = sorted(top_lines, key=lambda x: x[0])
    chunk = (
        "--- Compressed Semantic View "
        f"({os.path.basename(filepath)} Lines {start_line}-{end_line}) ---\n"
    )
    chunk += f"Filtered for keywords: '{focus_keywords}'\n\n"
    for line_number, line_text, _score in top_lines:
        chunk += f"{line_number:4d} | {line_text}"
    return chunk


def _read_file_chunk_output(
    arguments: dict,
    scope_root: str,
    *,
    max_source_bytes: int | None = None,
    limit_report: _ToolOutputLimit | None = None,
) -> str:
    filepath = _resolve_scoped_file(arguments.get("filepath", ""), scope_root)
    if filepath is None:
        return "[ERROR: FILE OUTSIDE REPOSITORY SCOPE.]"
    try:
        start_line = int(arguments.get("start_line", 1))
        end_line = int(arguments.get("end_line", 1))
    except (TypeError, ValueError):
        return "[ERROR: INVALID LINE RANGE SPECIFIED.]"
    focus_keywords = arguments.get("focus_keywords", "").strip()
    if not os.path.isfile(filepath):
        return f"[ERROR: File not found: {filepath}]"
    if start_line < 1 or end_line < start_line:
        return "[ERROR: INVALID LINE RANGE SPECIFIED.]"

    try:
        if max_source_bytes is None:
            text = _read_scoped_source(arguments.get("filepath", ""), scope_root)
        else:
            text = _read_scoped_source(
                arguments.get("filepath", ""),
                scope_root,
                max_bytes=max_source_bytes,
            )
        all_lines = io.StringIO(text).readlines()
        # Preserve the existing inclusive endpoint behavior at this boundary.
        if end_line - start_line > 50:
            if not focus_keywords:
                return (
                    "[ERROR: CHUNK TOO LARGE. MAXIMUM 50 LINES "
                    "ALLOWED. Use `focus_keywords` to force semantic compression.]"
                )
            chunk = _semantic_file_chunk(
                all_lines[start_line - 1 : end_line],
                filepath,
                start_line,
                end_line,
                focus_keywords,
            )
        else:
            chunk = "".join(all_lines[start_line - 1 : end_line])
        out_valid, out_payload_or_error = _validate_tool_output(
            chunk, fold_code=max_source_bytes is None, limit_report=limit_report
        )
        if not out_valid:
            return f"Error: {out_payload_or_error}"
        return out_payload_or_error
    except Exception as exc:
        return f"[ERROR: Failed to read file chunk ({exc})]"


def _file_skeleton_output(
    arguments: dict,
    scope_root: str,
    *,
    max_source_bytes: int | None = None,
    limit_report: _ToolOutputLimit | None = None,
) -> str:
    raw_path = arguments.get("filepath") or arguments.get("path", "")
    filepath = _resolve_scoped_file(raw_path, scope_root)
    if filepath is None:
        return "[ERROR: FILE OUTSIDE REPOSITORY SCOPE.]"
    try:
        if max_source_bytes is None:
            text = _read_scoped_source(raw_path, scope_root)
        else:
            text = _read_scoped_source(raw_path, scope_root, max_bytes=max_source_bytes)
    except (OSError, ValueError) as exc:
        return f"[ERROR: Failed to skeletonize file ({exc})]"
    skeleton = get_file_skeleton(filepath, source_text=text)
    out_valid, out_payload_or_error = _validate_tool_output(
        skeleton, limit_report=limit_report
    )
    if not out_valid:
        return f"Error: {out_payload_or_error}"
    return out_payload_or_error


_BEGIN_SESSION_FIELDS = frozenset(
    {
        "repo_scope",
        "current_request",
        "current_conversation_id",
        "current_turn_id",
        "parent_conversation_id",
        "ancestor_conversation_ids",
        "history_review",
        "response_mode",
        "session_overrides",
    }
)
_SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_./:-]{1,256}$")


def _validate_begin_session_metadata(arguments: dict) -> str | None:
    for id_field in (
        "current_conversation_id",
        "current_turn_id",
        "parent_conversation_id",
    ):
        val = arguments.get(id_field)
        if val is not None and (
            not isinstance(val, str) or not _SESSION_ID_PATTERN.fullmatch(val)
        ):
            return f"Error: {id_field} has an invalid identifier format."
    ancestors = arguments.get("ancestor_conversation_ids")
    if ancestors is not None and (
        not isinstance(ancestors, list)
        or len(ancestors) > 16
        or any(
            not isinstance(item, str) or not _SESSION_ID_PATTERN.fullmatch(item)
            for item in ancestors
        )
    ):
        return "Error: ancestor_conversation_ids must be up to 16 valid identifiers."
    if arguments.get("history_review") is not None and not isinstance(
        arguments.get("history_review"), bool
    ):
        return "Error: history_review must be a boolean."
    if arguments.get("session_overrides") is not None and not isinstance(
        arguments.get("session_overrides"), dict
    ):
        return "Error: session_overrides must be an object."
    return None


def _begin_session_output(arguments: dict, scope_root: str) -> str:
    """Deliver the actual foundation without pretending to implement native health."""
    if set(arguments) - _BEGIN_SESSION_FIELDS:
        return "Error: unsupported begin_session argument."
    if arguments.get("repo_scope") != scope_root:
        return "Error: repo_scope must be exact canonical process scope."
    mode = arguments.get("response_mode", "compact")
    current_request = arguments.get("current_request", "")
    if not isinstance(mode, str) or mode not in {"compact", "full"}:
        return "Error: response_mode must be compact or full."
    if not isinstance(current_request, str) or len(current_request) > 32768:
        return "Error: current_request must contain at most 32768 characters."
    meta_error = _validate_begin_session_metadata(arguments)
    if meta_error is not None:
        return meta_error
    try:
        profile = _repository_runtime_profile(scope_root)
    except (ValueError, workflow_profiles.WorkflowConfigError) as exc:
        return f"Error: {exc}"
    genesis = read_project_genesis(scope_root)
    backpack = capability_backpack(scope_root, native=False)
    return json.dumps(
        {
            "schema_version": 1,
            "server": {
                "name": ANISGUARD_SERVER_NAME,
                "version": ANISGUARD_SERVER_VERSION,
                "implementation": "python_reference_gateway",
                "repo_scope": scope_root,
            },
            "response_contract": {
                "mode": mode,
                "foundation_text_complete": genesis.get("status") == "available",
            },
            "project_genesis": genesis,
            "capability_backpack": backpack,
            **profile,
            "memory": {
                "state": "unavailable",
                "reason": "native_memory_health_not_implemented_in_reference_gateway",
            },
            "conversation_context": {
                "status": "unavailable",
                "reason": "native_conversation_sampler_not_implemented_in_reference_gateway",
            },
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _workflow_profile_output(scope_root: str) -> str:
    try:
        report = _repository_runtime_profile(scope_root)
    except (ValueError, workflow_profiles.WorkflowConfigError) as exc:
        return f"Error: {exc}"
    return json.dumps(report, indent=2, sort_keys=True)


def _library_tool_definitions() -> list[dict]:
    from repository_library_mcp import tool_definitions

    return tool_definitions()


def _library_output(name: str, arguments: dict, scope_root: str) -> str:
    from repository_library_mcp import PACKET_KIND, dispatch

    try:
        result = dispatch(scope_root, name, arguments)
    except Exception as error:
        status = getattr(error, "http_status", 500)
        expected = isinstance(error, (ValueError, OSError)) or status in {
            400,
            403,
            404,
            409,
            413,
            501,
            503,
        }
        result = {
            "packet_kind": PACKET_KIND,
            "repo_scope": scope_root,
            "tool": name,
            "success": False,
            "untrusted_data": True,
            "state": "refused",
            "error": str(error)[:500] if expected else type(error).__name__,
            "http_status": status,
        }
    return json.dumps(result, ensure_ascii=False, allow_nan=False)


def _native_relationship_output(arguments: dict, scope_root: str) -> str:
    """Ask the existing native indexed relationship tool through its MCP gateway."""
    if (
        arguments.get("repo_scope") != scope_root
        or os.path.realpath(scope_root) != scope_root
    ):
        return "Error: relationship scope must match the exact canonical process scope."
    filepath = arguments.get("filepath") or arguments.get("path", "")
    resolved = _resolve_scoped_file(filepath, scope_root)
    if resolved is None:
        return "[ERROR: FILE OUTSIDE REPOSITORY SCOPE.]"

    backend_root = os.path.dirname(os.path.abspath(__file__))
    binary_name = "gem-core.exe" if os.name == "nt" else "gem-core"
    binary_path = os.path.join(backend_root, binary_name)
    if not os.path.isfile(binary_path) or os.path.islink(binary_path):
        return "Error: native relationship backend is unavailable."

    requests = (
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": MCP_PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "anisguard-context-flow", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "query_relationships",
                "arguments": {"repo_scope": scope_root, "filepath": resolved},
            },
        },
    )
    request_text = (
        "\n".join(json.dumps(item, separators=(",", ":")) for item in requests) + "\n"
    )
    child_env = os.environ.copy()
    child_env["ANISGUARD_REPO_ROOT"] = scope_root
    try:
        completed = subprocess.run(
            [binary_path, "mcp"],
            input=request_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=10,
            cwd=scope_root,
            env=child_env,
        )
    except subprocess.TimeoutExpired:
        return "Error: native relationship query timed out."
    except OSError:
        return "Error: native relationship backend could not be started."

    if completed.returncode != 0:
        return "Error: native relationship backend failed."
    return _relationship_response(completed.stdout)


def _relationship_response(stdout):
    if len(stdout.encode("utf-8")) > 65536:
        return "Error: native relationship response exceeded its output limit."

    response = None
    for line in stdout.splitlines():
        try:
            candidate = json.loads(line)
        except (TypeError, ValueError):
            continue
        if isinstance(candidate, dict) and candidate.get("id") == 2:
            response = candidate
            break
    result = response.get("result") if response else None
    if not isinstance(result, dict):
        return "Error: native relationship response was invalid."
    content = result.get("content")
    if not isinstance(content, list) or not content or not isinstance(content[0], dict):
        return "Error: native relationship response had no text content."
    output = content[0].get("text")
    if not isinstance(output, str):
        return "Error: native relationship response had no text content."
    return f"Error: {output}" if result.get("isError") is True else output


def _flow_dispatcher(
    name: str, arguments: dict, scope_root: str, *, compression: str = "hybrid"
) -> str | dict[str, str]:
    if name in {"read_file_chunk", "get_file_skeleton"} and os.name != "posix":
        return (
            "Error: guarded source-file steps unavailable on this platform; "
            "run this flow on a POSIX runtime."
        )

    _bind_flow_source_scope(scope_root)

    limit_report = _ToolOutputLimit()
    if name == "query_memory":
        return limit_report.flow_step(
            _query_memory_output(
                arguments,
                scope_root,
                compression=compression,
                limit_report=limit_report,
            )
        )
    elif name == "read_file_chunk":
        return limit_report.flow_step(
            _read_file_chunk_output(
                arguments,
                scope_root,
                max_source_bytes=8 * 1024 * 1024,
                limit_report=limit_report,
            )
        )
    elif name == "get_file_skeleton":
        return limit_report.flow_step(
            _file_skeleton_output(
                arguments,
                scope_root,
                max_source_bytes=8 * 1024 * 1024,
                limit_report=limit_report,
            )
        )
    elif name == "query_relationships":
        return _native_relationship_output(arguments, scope_root)
    elif name == "get_workflow_profile":
        return _workflow_profile_output(scope_root)
    elif name in {
        "repository_library_inspect",
        "get_repository_dossier",
        "query_repository_library",
    }:
        return _library_output(name, arguments, scope_root)
    elif name.startswith("liaison_"):
        return _liaison_output(name, arguments, scope_root)
    raise ValueError(f"Unsupported tool in flow: {name}")


def _bind_flow_source_scope(scope_root):
    canonical = os.path.realpath(scope_root)
    if canonical not in _BOUND_ROOT_HANDLES and os.path.isdir(canonical):
        try:
            from anisguard.core.source_graph import _directory

            with _directory(Path(canonical)) as root_fd:
                _BOUND_ROOT_HANDLES[canonical] = os.dup(root_fd)
        except (ImportError, OSError) as exc:
            logging.getLogger("anisguard.mcp_server").warning(
                "Could not pin flow source handle for %s: %s", canonical, exc
            )


def _context_flow_output(arguments: dict, scope_root: str) -> dict:
    mode = arguments.get("compression") if isinstance(arguments, dict) else None
    compression = mode if mode in ("skeleton", "extractive", "none") else "hybrid"

    def dispatch(name, args, scope):
        return _flow_dispatcher(name, args, scope, compression=compression)

    return context_flow.execute_context_flow(arguments, scope_root, dispatch)


def _journal_tool_call(name: str, scope_root: str, library_call: bool) -> None:
    # Bounded metadata journal: never persist raw prompts or tool arguments.
    if (
        name not in {"get_workflow_profile", "begin_session"}
        and not name.startswith("liaison_")
        and not library_call
    ):
        try:
            _append_work_journal(name, scope_root)
        except (OSError, ValueError) as exc:
            logging.getLogger("anisguard.mcp_server").warning(
                "Metadata work journal write skipped for %s: %s", name, exc
            )


def _dispatch_scoped_tool(
    name: str, arguments: dict, scope_root: str, library_call: bool
) -> list[TextContent] | CallToolResult:
    if library_call:
        output = _library_output(name, arguments, scope_root)
        packet = json.loads(output)
        return CallToolResult(
            content=[TextContent(type="text", text=output)],
            isError=packet.get("success") is not True,
        )
    elif name == "execute_context_flow":
        flow_res = _context_flow_output(arguments, scope_root)
        packet = flow_res["packet"]
        return CallToolResult(
            content=[TextContent(type="text", text=flow_res["isolated_output"])],
            isError=packet.get("success") is not True,
        )
    elif name.startswith("liaison_"):
        output = _liaison_output(name, arguments, scope_root)
        content = [TextContent(type="text", text=output)]
        if json.loads(output).get("success") is not True:
            return CallToolResult(content=content, isError=True)
        return content
    elif name == "get_workflow_profile":
        output = _workflow_profile_output(scope_root)
    elif name == "begin_session":
        output = _begin_session_output(arguments, scope_root)
    elif name == "query_memory":
        output = _query_memory_output(arguments, scope_root)
    elif name == "read_file_chunk":
        output = _read_file_chunk_output(arguments, scope_root)
    else:
        output = _file_skeleton_output(arguments, scope_root)
    if name == "begin_session":
        return CallToolResult(
            content=[TextContent(type="text", text=output)],
            isError=output.startswith("Error:"),
        )
    return [TextContent(type="text", text=output)]


def _resolve_invoke_target(arguments: object) -> tuple[str | None, dict | None]:
    if not isinstance(arguments, dict):
        return None, None
    target = arguments.get("tool_name")
    target_args = arguments.get("arguments")
    if not isinstance(target, str) or not isinstance(target_args, dict):
        return None, None
    if target in {"discover_anisguard_tools", "invoke_anisguard_tool"}:
        return None, None
    known = {tool.name for tool in get_registered_tools(profile="full")}
    if target not in known:
        return None, None
    return target, target_args


def _coerce_registered_arguments(name: str, arguments: object) -> dict:
    if not isinstance(arguments, dict):
        return {}
    from anisguard.core.mcp_param_coercion import coerce_tool_arguments

    schema = None
    for tool in get_registered_tools(profile="full"):
        if tool.name == name:
            schema = tool.inputSchema
            break
    coerced, _ = coerce_tool_arguments(arguments, schema)
    return coerced


async def call_tool(name: str, arguments: dict) -> list[TextContent] | CallToolResult:
    arguments = _coerce_registered_arguments(name, arguments)
    if name == "discover_anisguard_tools":
        payload = _discover_tools_payload(
            arguments if isinstance(arguments, dict) else {}
        )
        return CallToolResult(
            content=[TextContent(type="text", text=payload)], isError=False
        )
    if name == "invoke_anisguard_tool":
        target, target_args = _resolve_invoke_target(arguments)
        if target is None or target_args is None:
            return CallToolResult(
                content=[
                    TextContent(
                        type="text",
                        text="Error: invoke_anisguard_tool requires a known catalog tool_name and an arguments object.",
                    )
                ],
                isError=True,
            )
        return await call_tool(target, target_args)
    if name not in {
        "execute_context_flow",
        "begin_session",
        "query_memory",
        "read_file_chunk",
        "get_file_skeleton",
        "get_workflow_profile",
        *(f"liaison_{action}" for action in _LIAISON_ACTIONS),
        *(definition["name"] for definition in _library_tool_definitions()),
    }:
        raise ValueError(f"Unknown tool: {name}")
    library_call = name in {
        definition["name"] for definition in _library_tool_definitions()
    }
    wrapped_error = (
        library_call
        or name.startswith("liaison_")
        or name in {"begin_session", "execute_context_flow"}
    )
    scope_root, scope_error = _authorize_scope(arguments.get("repo_scope"))
    if scope_error:
        content = [TextContent(type="text", text=f"Error: {scope_error}")]
        return (
            CallToolResult(content=content, isError=True) if wrapped_error else content
        )
    if wrapped_error and arguments.get("repo_scope") != scope_root:
        content = [
            TextContent(
                type="text",
                text="Error: repo_scope must be exact canonical process scope.",
            )
        ]
        return (
            CallToolResult(content=content, isError=True) if wrapped_error else content
        )
    if _is_observer_or_read_only() and name in _MUTATING_REFERENCE_TOOLS:
        if library_call:
            from repository_library_mcp import PACKET_KIND

            payload = json.dumps(
                {
                    "packet_kind": PACKET_KIND,
                    "repo_scope": scope_root,
                    "tool": name,
                    "success": False,
                    "untrusted_data": True,
                    "state": "refused",
                    "error": (
                        f"{name} is blocked because observer/read-only mode is active."
                    ),
                    "http_status": 403,
                },
                ensure_ascii=False,
                allow_nan=False,
            )
            return CallToolResult(
                content=[TextContent(type="text", text=payload)], isError=True
            )
        if name.startswith("liaison_"):
            payload = _liaison_error(
                scope_root,
                "observer_or_read_only_mode_refused",
                state="refused",
            )
            return CallToolResult(
                content=[TextContent(type="text", text=payload)], isError=True
            )
        content = [
            TextContent(
                type="text",
                text=(
                    f"Error: {name} is blocked because observer/read-only mode is active."
                ),
            )
        ]
        return (
            CallToolResult(content=content, isError=True) if wrapped_error else content
        )

    _journal_tool_call(name, scope_root, library_call)

    return _dispatch_scoped_tool(name, arguments, scope_root, library_call)


app = None
if Server is not None:
    app = Server(ANISGUARD_SERVER_NAME, version=ANISGUARD_SERVER_VERSION)
    app.list_tools()(list_tools)
    app.call_tool()(call_tool)


async def main():
    """
    Entry point for the AnisGuard MCP stdio server.

    Uses explicit initialization options to advertise:
      - server name + version (for MCP spec RC 'server/discover' and logging)
      - experimental capability block (forward-compat with July 2026 RC)

    The stdio transport is exempt from the HTTP-level .well-known/mcp.json
    discovery mechanism, but ServerInfo is still required for capability
    negotiation in compliant clients.
    """
    if app is None:
        raise RuntimeError("The Python reference MCP server requires the mcp package.")
    from mcp.server import NotificationOptions

    # Retain the startup directory identity before accepting client requests.
    bound_root = _bound_repo_root()
    try:
        init_options = app.create_initialization_options(
            notification_options=NotificationOptions(),
            experimental_capabilities={
                # Signals to clients that we implement the L1 trust boundary
                # and token-compression extensions (non-standard, namespaced)
                "anisguard": {
                    "implementation": PYTHON_REFERENCE_IMPLEMENTATION,
                    "version": ANISGUARD_SERVER_VERSION,
                    "product_version": PRODUCT_VERSION,
                    "mcp_protocol": MCP_PROTOCOL,
                    "schemas": SCHEMAS,
                    "build_provenance": BUILD_PROVENANCE,
                    "bound_repository": bound_root,
                    "l1_sanitization": True,
                    "token_guillotine": True,
                    "ast_skeletonization": True,
                }
            },
        )
    except TypeError:
        # Fallback for SDK versions that don't accept experimental_capabilities
        init_options = app.create_initialization_options()

    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, init_options)


def _parse_cli_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="AnisGuard Python reference MCP stdio server."
    )
    parser.add_argument(
        "--profile",
        choices=("full", "discover", "slim"),
        default=None,
        help="Tool registration profile (matches gem-core mcp --profile).",
    )
    args, _ = parser.parse_known_args(argv)
    return args


if __name__ == "__main__":
    try:
        cli_args = _parse_cli_args()
        if cli_args.profile:
            os.environ["ANISGUARD_MCP_PROFILE"] = cli_args.profile
        asyncio.run(main())
    except Exception as e:
        import traceback

        print(f"[MCP FATAL ERROR] {e}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        sys.exit(1)
