#!/usr/bin/env python3
"""Proactive Cognitive Turn Router, Delta Context Tracker, and Anti-Loop Circuit Breaker.

Runs inside AnisGuard's startup hook boundary in < 25 ms with zero network calls:
1. Classifies an advisory Cognitive Gear (pause_or_ack, question_or_audit,
   surgical_fix, deep_build, historical_recall) while preserving
   `meaning_is_permission_grant: false`.
2. Proactively routes high-confidence On-Demand Skill Vault matches (BM25 +
   Unified Learning priors) with strict zero-noise gating so ordinary coding
   turns pay 0 bytes of skill clutter.
3. Proactively queries the Zstd Bi-Temporal Cold Archive ONLY on historical cues,
   selectively decompressing at most 2 matching records.
4. Flags explicit linked peer workspaces (e.g., peer-workstation) without crossing
   mutation boundaries.
5. Tracks per-session packet continuity fingerprints (Delta Context) and detects
   3+ turn stuck/repeating fix loops (Anti-Loop Circuit Breaker).
6. Persists `.agents/working/last-turn-route-v1.json` for the native Antigravity
   2.0 MCP App "This Turn (Live Brain)" panel.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import sys
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    _repo_root = str(Path(__file__).resolve().parents[2])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)

_LOG = logging.getLogger("anisguard.turn_router")


def _record_degraded(
    degraded: list[str] | None,
    stage: str,
    exc: BaseException,
) -> None:
    """Log and surface degraded routing sub-stages instead of swallowing errors silently."""
    _LOG.warning("turn_router degraded at %s: %s", stage, exc)
    if degraded is not None and len(degraded) < 12:
        degraded.append(f"{stage}:{type(exc).__name__}")


ROUTE_SCHEMA_VERSION = 1
MAX_ROUTE_BLOCK_BYTES = 2600
MAX_COLD_EXCERPT_BYTES = 1200
MAX_TRANSIENT_SKILL_EXCERPT_BYTES = 460
MAX_TRACKED_SESSIONS = 12
MAX_HISTORY_TURNS = 6

# High-precision skill routing thresholds (calibrated empirically with length-normalized BM25)
SKILL_MIN_SCORE = 11.5
FOREIGN_PLUGIN_MIN_SCORE = 12.5
TRANSIENT_SNIPPET_MIN_SCORE = 16.5

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")
_FILE_REF_RE = re.compile(
    r"\b([a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*\.(?:py|cpp|hpp|c|h|ts|tsx|js|jsx|html|css|json|md|ps1|sh|yaml|yml|sql))\b"
)

_GENERIC_TOKENS = frozenset(
    {
        "the",
        "and",
        "for",
        "that",
        "this",
        "with",
        "from",
        "have",
        "what",
        "when",
        "where",
        "which",
        "about",
        "into",
        "your",
        "just",
        "make",
        "need",
        "want",
        "please",
        "could",
        "would",
        "should",
        "there",
        "here",
        "fix",
        "run",
        "check",
        "status",
        "test",
        "tests",
        "pytest",
        "update",
        "build",
        "read",
        "write",
        "search",
        "list",
        "create",
        "error",
        "errors",
        "debug",
        "server",
        "client",
        "code",
        "file",
        "files",
        "data",
        "query",
        "guide",
        "help",
        "setup",
        "config",
        "project",
        "repo",
        "repository",
        "app",
        "application",
        "script",
        "tool",
        "tools",
        "work",
        "working",
        "change",
        "changes",
        "add",
        "remove",
        "delete",
        "clean",
        "git",
        "warm",
        "socket",
        "timeout",
        "issue",
        "issues",
        "bug",
        "bugs",
        "system",
        "local",
        "user",
        "owner",
        "turn",
        "context",
        "memory",
        "plan",
        "review",
        "audit",
        "inspect",
        "show",
        "tell",
        "explain",
        "continue",
        "next",
        "done",
        "good",
        "great",
        "thanks",
        "okay",
        "sure",
        # Conversational & generic software stop-words (prevents false skill hits)
        "or",
        "so",
        "to",
        "in",
        "on",
        "at",
        "by",
        "is",
        "be",
        "it",
        "as",
        "we",
        "me",
        "my",
        "up",
        "if",
        "no",
        "go",
        "do",
        "can",
        "get",
        "got",
        "like",
        "deep",
        "back",
        "also",
        "some",
        "more",
        "very",
        "been",
        "even",
        "then",
        "than",
        "them",
        "they",
        "will",
        "really",
        "going",
        "think",
        "maybe",
        "still",
        "already",
        "whenever",
        "whatever",
        "ready",
        "ahead",
        "either",
        "both",
        "split",
        "wave",
        "now",
        "out",
        "all",
        "are",
        "was",
        "were",
        "not",
        "but",
        "you",
        "our",
        "its",
        "can't",
        "don't",
        "i'm",
        "you've",
        "that's",
        "didn't",
        "something",
        "because",
        "quite",
        "hot",
        "coming",
        "fan",
        "fans",
        "lol",
        "btw",
        "excellent",
        "yeah",
        "mate",
        "routes",
        "routing",
        "route",
        "static",
        "phase",
        "cap",
        "boot",
        "install",
        "find",
        "finding",
        "testing",
        "main",
        "load",
        "fault",
        "faults",
        "checks",
        "running",
        "expand",
        "screen",
        "turning",
        "thing",
        "things",
        "bunch",
        "left",
        "close",
        "getting",
        "optimized",
        "usage",
        "capability",
        "normal",
        "cases",
        "types",
        "narrow",
        "built",
        "sweep",
        "marathons",
        "marathon",
        "nook",
        "cranny",
        "mind",
        "keep",
        "why",
        "how",
        "who",
        "slow",
        "fast",
        "quick",
        "speed",
        "problem",
        "problems",
        "better",
        "best",
        # Contraction stems & conversational verbs/adverbs (prevents false skill hits)
        "don",
        "won",
        "didn",
        "doesn",
        "couldn",
        "wouldn",
        "shouldn",
        "haven",
        "hasn",
        "hadn",
        "isn",
        "aren",
        "wasn",
        "weren",
        "doing",
        "saying",
        "talking",
        "trying",
        "making",
        "looking",
        "using",
        "wanting",
        "having",
        "being",
        "seeing",
        "knowing",
        "thinking",
        "feeling",
        "giving",
        "taking",
        "putting",
        "telling",
        "asking",
        "calling",
        "anything",
        "anyone",
        "anyway",
        "actually",
        "basically",
        "honestly",
        "literally",
        "probably",
        "obviously",
        "certainly",
        "definitely",
        "mostly",
        "simply",
        "suppose",
        "supposed",
        "pretty",
        "sort",
        "kind",
        "rather",
        "perhaps",
        "though",
        "although",
        "however",
        "therefore",
        "otherwise",
        "meanwhile",
        "instead",
        "through",
        "against",
        "between",
        "around",
        "without",
        "within",
        "during",
        "before",
        "after",
        "since",
        "until",
        "while",
        "their",
        "these",
        "those",
        "other",
        "another",
        "every",
        "everything",
        "nothing",
        "someone",
        "nobody",
        "everyone",
        "always",
        "never",
        "often",
        "sometimes",
        "usually",
        "again",
        "almost",
        "enough",
        "same",
        "whole",
        "entire",
        "truly",
        "clearly",
        "directly",
        "exactly",
        "especially",
        "generally",
        "specifically",
        "particularly",
        "said",
        "guess",
        "mean",
        "seems",
        "come",
        "yep",
        "yet",
        # Meta-prompt & generic conversation words (prevents bogus disabled-plugin hits)
        "any",
        "used",
        "use",
        "uses",
        "open",
        "opened",
        "repos",
        "prompt",
        "prompts",
        "gemini",
        "google",
        "codex",
        "claude",
        "model",
        "models",
        "agent",
        "agents",
        "session",
        "sessions",
        "conversation",
        "conversations",
        "chat",
        "window",
        "windows",
        "builds",
        "outside",
        "inside",
        "scope",
        "checking",
        "systems",
        "memories",
        "interference",
        "report",
        "broadly",
        "currently",
        "actual",
        "exact",
        "right",
        "moment",
        "days",
        "ago",
        "first",
        "last",
        "two",
        "four",
        "feel",
        "feels",
        "sound",
        "sounds",
        "unsure",
        "advice",
        "certain",
        "aspects",
        "relation",
        "each",
        "know",
        "give",
        "take",
        "put",
        "look",
        "understand",
        "understanding",
        "assess",
        "assessing",
        "assessment",
        "similar",
        "overall",
        "major",
        "missed",
        "missing",
        "point",
        "base",
        "bases",
        "factor",
        "factors",
        "category",
        "categories",
        "finish",
        "line",
        "lines",
        "public",
        "private",
        "view",
        # Additional conversational prose & generic dev filler (H1)
        "of",
        "an",
        "he",
        "she",
        "his",
        "her",
        "us",
        "did",
        "does",
        "off",
        "per",
        "via",
        "onto",
        "upon",
        "see",
        "sees",
        "seen",
        "saw",
        "say",
        "says",
        "changing",
        "changed",
        "package",
        "packages",
        "instruction",
        "instructions",
        "true",
        "false",
        "null",
        "none",
        "skill",
        "skills",
        "hook",
        "hooks",
        "works",
        "worked",
        "building",
        "module",
        "modules",
        "codes",
        "coding",
        "checked",
        "fixes",
        "fixed",
        "fixing",
        "tested",
        "plans",
        "planning",
        "planned",
        "updates",
        "updating",
        "updated",
        "library",
        "libraries",
        "plugin",
        "plugins",
        "looks",
        "looked",
        "wants",
        "wanted",
        "needs",
        "needed",
        "makes",
        "made",
        "takes",
        "took",
        "taken",
        "gives",
        "gave",
        "given",
        "gets",
        "keeps",
        "kept",
        "puts",
        "set",
        "sets",
        "shows",
        "shown",
        "tells",
        "told",
        "asks",
        "asked",
        "try",
        "tries",
        "tried",
        "finds",
        "found",
        "knows",
        "known",
        "thinks",
        "thought",
        "means",
        "meant",
        "seemed",
        "felt",
        "helps",
        "helped",
        "runs",
        "ran",
        "call",
        "calls",
        "called",
        "start",
        "starts",
        "started",
        "stop",
        "stops",
        "stopped",
        "reads",
        "writes",
        "written",
        "wrote",
        "edit",
        "edits",
        "editing",
        "edited",
        "adds",
        "added",
        "removes",
        "removed",
        "deletes",
        "deleted",
        "creates",
        "created",
        "cleans",
        "cleaned",
        "ensure",
        "ensures",
        "ensured",
        "verify",
        "verifies",
        "verified",
        "avoid",
        "avoids",
        "avoided",
        "prevent",
        "prevents",
        "prevented",
        "handle",
        "handles",
        "handled",
        "support",
        "supports",
        "supported",
        "include",
        "includes",
        "included",
        "contain",
        "contains",
        "contained",
        "provide",
        "provides",
        "provided",
        "require",
        "requires",
        "required",
        "allow",
        "allows",
        "allowed",
        "enable",
        "enables",
        "enabled",
        "disable",
        "disables",
        "disabled",
        "cover",
        "covers",
        "covered",
        "mention",
        "mentions",
        "mentioned",
        "describe",
        "describes",
        "described",
        "explains",
        "explained",
        "inspects",
        "inspected",
        "reviews",
        "reviewed",
        "audits",
        "audited",
        "searches",
        "searched",
        "loads",
        "loaded",
        "save",
        "saves",
        "saved",
        "opens",
        "closes",
        "closed",
        "wait",
        "let",
        "lets",
        "has",
        "had",
        "e.g",
        "i.e",
        "etc",
        "cheers",
        "rambling",
        "dictate",
        "lately",
        "overthinking",
        "lots",
        "forth",
        "today",
        "path",
        "paths",
        "name",
        "names",
        "item",
        "items",
        "entry",
        "entries",
        "step",
        "steps",
        "way",
        "ways",
        "time",
        "times",
        "text",
        "info",
        "detail",
        "details",
        "note",
        "notes",
        "result",
        "results",
        "output",
        "input",
        "value",
        "values",
        "mode",
        "modes",
        "state",
        "states",
        "option",
        "options",
        "setting",
        "settings",
        "default",
        "defaults",
        "common",
        "shared",
        "general",
        "specific",
        "practices",
        "existing",
        "recent",
        "latest",
        "wrong",
        "real",
        "bad",
        "worse",
        "worst",
        "well",
    }
)

_FOREIGN_DOMAIN_PLUGINS = frozenset(
    {
        "android-cli-plugin",
        "arize-skills",
        "biophysics",
        "chemistry",
        "chrome-devtools-plugin",
        "data-agent-kit-plugin",
        "firebase",
        "flutter",
        "gemini-api",
        "genomics",
        "google-antigravity-sdk",
        "google-developer-knowledge",
        "google-maps-platform",
        "google_maps_platform",
        "modern-web-guidance-plugin",
        "neuroscience",
        "plugins",
        "robotics",
        "science",
        "science-overview",
        "scientific-literature",
        "structural-biology",
    }
)

# Explicit domain/plugin-specific anchor tokens required before any foreign domain plugin
# can match or emit transient_quick_start (generic English/dev prose never satisfies this).
_FOREIGN_PLUGIN_ANCHORS: dict[str, frozenset[str]] = {
    "android-cli-plugin": frozenset(
        {
            "android",
            "adb",
            "avd",
            "emulator",
            "jetpack",
            "compose",
            "kotlin",
            "gradle",
            "apk",
            "aab",
            "logcat",
        }
    ),
    "arize-skills": frozenset(
        {
            "arize",
            "phoenix",
            "otlp",
            "opentelemetry",
            "langsmith",
            "langfuse",
            "braintrust",
        }
    ),
    "biophysics": frozenset(
        {
            "biophysics",
            "biophysical",
            "cryo-em",
            "cryoem",
            "gromacs",
            "amber",
            "charmm",
            "namd",
            "openmm",
            "docking",
        }
    ),
    "chemistry": frozenset(
        {
            "chemistry",
            "cheminformatics",
            "rdkit",
            "smiles",
            "smarts",
            "inchikey",
            "inchi",
            "clogp",
            "tpsa",
            "pubchem",
            "chembl",
            "nmr",
            "retrosynthesis",
            "qsar",
            "admet",
            "ligand",
            "cofolding",
        }
    ),
    "chrome-devtools-plugin": frozenset(
        {
            "chrome-devtools",
            "devtools",
            "core-web-vitals",
            "cwv",
            "lcp",
            "inp",
            "cls",
            "lighthouse",
            "samesite",
            "a11y-debugging",
        }
    ),
    "data-agent-kit-plugin": frozenset(
        {
            "data-agent-kit",
            "dak",
            "bigquery",
            "bigframes",
            "bigtable",
            "dataform",
            "dbt",
            "dataflow",
            "dataproc",
            "airflow",
            "composer",
            "msaa",
            "bq",
            "gcloud",
            "gcp",
            "gcsfuse",
            "cloud-sql",
            "alloydb",
            "spanner",
            "looker",
            "lakehouse",
            "dataplex",
            "sqlx",
        }
    ),
    "firebase": frozenset(
        {
            "firebase",
            "firestore",
            "crashlytics",
            "fcm",
            "firebaserc",
            "app-hosting",
            "pbxproj",
        }
    ),
    "flutter": frozenset(
        {
            "flutter",
            "dart",
            "pubspec",
            "renderflex",
            "statefulwidget",
            "statelesswidget",
            "buildcontext",
            "cupertino",
            "riverpod",
            "bloc",
        }
    ),
    "gemini-api": frozenset(
        {
            "gemini-api",
            "genai",
            "google-genai",
            "genie-4",
            "gemini-live",
            "omni-flash",
            "interactions-api",
            "gemini-api-cli",
            "gemini-api-dev",
        }
    ),
    "genomics": frozenset(
        {
            "genomics",
            "genomic",
            "alphagenome",
            "gwas",
            "ensembl",
            "encode",
            "vcf",
            "variant",
            "alleles",
            "allele",
            "crispr",
            "rna-seq",
            "rnaseq",
            "sequencing",
            "chromatin",
            "dna",
            "fastq",
            "bam",
        }
    ),
    "google-antigravity-sdk": frozenset(
        {"google-antigravity-sdk", "antigravity-sdk", "agy-sdk"}
    ),
    "google-developer-knowledge": frozenset(
        {"google-developer-knowledge", "developer-knowledge"}
    ),
    "google-maps-platform": frozenset(
        {
            "google-maps",
            "maps-platform",
            "geocode",
            "geocoding",
            "streetview",
            "places-api",
            "directions-api",
            "distance-matrix",
            "polyline",
            "geofence",
            "geofencing",
            "markerclusterer",
            "latlng",
        }
    ),
    "google_maps_platform": frozenset(
        {
            "google-maps",
            "google_maps",
            "maps-platform",
            "geocode",
            "geocoding",
            "streetview",
            "places-api",
            "directions-api",
            "distance-matrix",
            "polyline",
            "geofence",
            "geofencing",
            "markerclusterer",
            "latlng",
        }
    ),
    "modern-web-guidance-plugin": frozenset(
        {
            "modern-web-guidance",
            "manifest-v3",
            "chrome-extension",
            "declarativenetrequest",
            "view-transitions",
            "anchor-positioning",
            "container-queries",
            "passkeys",
        }
    ),
    "neuroscience": frozenset(
        {
            "neuroscience",
            "eeg",
            "meg",
            "fmri",
            "nwb",
            "allen-brain",
            "neuron",
            "neurons",
            "synapse",
            "synaptic",
            "connectome",
            "electrophysiology",
        }
    ),
    "plugins": frozenset({"scienceskillscommon"}),
    "robotics": frozenset(
        {
            "robotics",
            "ros",
            "ros2",
            "gazebo",
            "moveit",
            "urdf",
            "mujoco",
            "isaac",
            "kinematics",
            "slam",
            "lidar",
            "actuator",
            "manipulator",
        }
    ),
    "science": frozenset({"science-skills-common"}),
    "science-overview": frozenset({"science-overview"}),
    "scientific-literature": frozenset(
        {
            "scientific-literature",
            "arxiv",
            "biorxiv",
            "medrxiv",
            "europepmc",
            "pubmed",
            "openalex",
            "clinicaltrials",
            "openfda",
            "preprint",
            "preprints",
        }
    ),
    "structural-biology": frozenset(
        {
            "structural-biology",
            "alphafold",
            "uniprot",
            "pdb",
            "mmcif",
            "cif",
            "pymol",
            "foldseek",
            "interpro",
            "reactome",
            "biomolecular",
            "protein",
            "proteins",
            "msa",
            "clustal",
            "mmseqs2",
            "blast",
            "ncbi",
        }
    ),
}

_READONLY_RE = re.compile(
    r"\b(?:read[- ]only|explain only|no (?:code )?changes|no edits|"
    r"do not (?:edit|change|modify|implement)|don['’]t (?:edit|change|modify|implement)|"
    r"wait|pause|hold on|stop right there)\b",
    re.I,
)

_PAUSE_SHORT_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|k|cool|nice|great|thanks|thank you|got it|wait|stop|pause|hold on|sounds good|cheers|yep|yes|no)[,.\s!?]*){1,3}$",
    re.I,
)

_HISTORICAL_QUESTION_RE = re.compile(
    r"\b(?:why did|what did|when did|how did|where did|remember when|did we earlier|was it earlier)\b",
    re.I,
)

_HISTORICAL_RE = re.compile(
    r"\b(?:earlier (?:decision|session|run|version|conversation|commit|chat)|"
    r"previously (?:decided|agreed|built|used|discussed|configured|changed)|"
    r"history|historical|archived (?:decision|session|memory|note|record)|cold archive|archival memory|"
    r"why did (?:we|it)|what did we|superseded|before we|months? ago|weeks? ago|"
    r"last week|last month|original(?:ly)?|"
    r"rollback|remember when|back when|past decision|past conversations?)\b",
    re.I,
)

_CHOICE_DECISION_RE = re.compile(
    r"\b(?:should we|should i|which (?:one|option|approach|way)|option [a-z0-9]|"
    r"choice|choose|tradeoff|trade-off|separate|parity|license|licensing|"
    r"instead of|or should|what do you reckon|how should we|decide|decision)\b",
    re.I,
)

# Deterministic zero-AI triggers: exact file extensions or error signatures wake
# the exact vault skill / playbook in < 1 ms without fuzzy word guessing.
_DETERMINISTIC_TRIGGERS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(
            r"RenderFlex overflowed|Vertical viewport was given unbounded height", re.I
        ),
        "flutter:flutter-fix-layout-issues",
        "exact_error_signature",
    ),
    (
        re.compile(r"\bfirestore\.rules\b", re.I),
        "firebase:firestore-rules-creation",
        "exact_filename_trigger",
    ),
    (
        re.compile(r"\b[a-zA-Z0-9_.-]+\.sqlx\b", re.I),
        "data-agent-kit-plugin:dataform-bigquery",
        "exact_extension_trigger",
    ),
    (
        re.compile(r"\b[a-zA-Z0-9_.-]+\.pbxproj\b", re.I),
        "firebase:xcode-project-setup",
        "exact_extension_trigger",
    ),
    (
        re.compile(r"\b[a-zA-Z0-9_.-]+\.(?:pdb|cif|mmcif)\b", re.I),
        "structural-biology:biomolecular-structure-viewer",
        "exact_extension_trigger",
    ),
    (
        re.compile(r"\b[a-zA-Z0-9_.-]+\.vcf\b", re.I),
        "genomics:alphagenome-variant-impact-score",
        "exact_extension_trigger",
    ),
)

_DEEP_BUILD_RE = re.compile(
    r"\b(?:implement|build|wire|upgrade|refactor|marathon|carry out|"
    r"promote|cutover|migrate|integrate|complete|end[- ]to[- ]end|"
    r"full run|get it done|all of it)\b",
    re.I,
)

_SURGICAL_FIX_RE = re.compile(
    r"\b(?:fix|bug|error|broken|failing|failed|timeout|crash|traceback|patch|"
    r"tweak|typo|lint|pytest|regression|not working|doesn['’]t work|stuck)\b",
    re.I,
)

_LOOP_CUE_RE = re.compile(
    r"\b(?:still|again|same error|same bug|still broken|still failing|"
    r"didn['’]t work|doesn['’]t work|not working|stuck|loop|circling|retry|broken)\b",
    re.I,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_CONTRACTION_RE = re.compile(r"\b([a-z]{1,12})['’](?:t|re|ve|ll|m|d|s)\b")


def _tokenize(text: str) -> list[str]:
    if not text:
        return []
    cleaned = _CONTRACTION_RE.sub(
        lambda m: (
            m.group(1)
            if len(m.group(1)) >= 4 and m.group(1) not in _GENERIC_TOKENS
            else " "
        ),
        text.lower(),
    )
    return [tok for tok in _TOKEN_RE.findall(cleaned) if 2 <= len(tok) <= 42]


def _domain_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in _tokenize(text)
        if len(tok) >= 3 and tok not in _GENERIC_TOKENS and not tok.isdigit()
    }


def _expand_skill_tokens(text: str) -> set[str]:
    """Extract domain tokens plus hyphen/underscore sub-parts for skill matching."""
    out: set[str] = set()
    for tok in _tokenize(text):
        if len(tok) >= 3 and tok not in _GENERIC_TOKENS and not tok.isdigit():
            out.add(tok)
        if "-" in tok or "_" in tok:
            for part in re.split(r"[-_]+", tok):
                if (
                    len(part) >= 2
                    and part not in _GENERIC_TOKENS
                    and not part.isdigit()
                ):
                    out.add(part)
    return out


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    if path.is_symlink():
        raise OSError(f"refusing to overwrite symlinked state file: {path}")
    if path.parent.name == "ordinary-activity":
        path.parent.parent.mkdir(parents=True, exist_ok=True)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        if os.name == "posix" and not path.parent.is_symlink():
            try:
                if path.parent.stat().st_uid == os.getuid():
                    os.chmod(path.parent, 0o700)
            except OSError as exc:
                sys.stderr.write(
                    f"[turn_router] chmod 0o700 skipped on {path.parent}: {exc}\n"
                )
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    raw = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
    )
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def _preserve_corrupt_json(path: Path, reason: str, *, read_only: bool) -> bool:
    """Quarantine corrupt JSON state to <stem>.corrupt.<UTC_TS><suffix> without following symlinks."""
    if path.is_symlink():
        sys.stderr.write(
            f"[turn_router] refusing symlinked JSON state at {path} ({reason})\n"
        )
        return False
    if read_only:
        sys.stderr.write(
            f"[turn_router] corrupt JSON state at {path} ({reason}); read_only=True leaving intact\n"
        )
        return False
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = path.parent / f"{path.stem}.corrupt.{ts}{path.suffix}"
    if backup.exists() or backup.is_symlink():
        backup = (
            path.parent
            / f"{path.stem}.corrupt.{ts}.{uuid.uuid4().hex[:6]}{path.suffix}"
        )
    try:
        os.replace(path, backup)
    except OSError as exc:
        sys.stderr.write(
            f"[turn_router] corrupt JSON state at {path} ({reason}); backup failed: {exc}\n"
        )
        return False
    sys.stderr.write(
        f"[turn_router] corrupt JSON state at {path} ({reason}); preserved to {backup}\n"
    )
    return True


def _load_json_state(
    path: Path,
    *,
    validator: Callable[[Any], bool],
    default: dict[str, Any],
    stage: str,
    read_only: bool,
    degraded_signals: list[str] | None = None,
) -> tuple[dict[str, Any], bool, bool]:
    """Load and validate a JSON state file safely, preserving corrupt payloads on failure.

    Returns (payload, safe_to_write, had_corruption).
    """
    if path.is_symlink():
        err = OSError("refusing symlinked state file")
        _record_degraded(degraded_signals, stage, err)
        sys.stderr.write(f"[turn_router] refusing symlinked state file {path}\n")
        return dict(default), False, True
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return dict(default), True, False
    except OSError as exc:
        _record_degraded(degraded_signals, stage, exc)
        sys.stderr.write(f"[turn_router] could not read state file {path}: {exc}\n")
        return dict(default), False, True

    try:
        with os.fdopen(fd, "rb") as stream:
            raw_bytes = stream.read()
        loaded = json.loads(raw_bytes.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        _record_degraded(degraded_signals, stage, exc)
        preserved = _preserve_corrupt_json(
            path, type(exc).__name__, read_only=read_only
        )
        return dict(default), preserved, True

    if not validator(loaded):
        err = ValueError("schema validation failed")
        _record_degraded(degraded_signals, stage, err)
        preserved = _preserve_corrupt_json(path, "invalid_schema", read_only=read_only)
        return dict(default), preserved, True
    return loaded, True, False


def classify_cognitive_gear(prompt: str) -> dict[str, Any]:
    """Deterministically classify prompt into an advisory cognitive gear."""
    text = (prompt or "").strip()
    words = text.split()
    readonly = bool(_READONLY_RE.search(text))
    historical_cue = bool(_HISTORICAL_RE.search(text))
    deep_cue = bool(_DEEP_BUILD_RE.search(text))
    fix_cue = bool(_SURGICAL_FIX_RE.search(text))

    if not text or (len(words) <= 5 and _PAUSE_SHORT_RE.match(text)):
        gear = "pause_or_ack"
        axes = {
            "investigation_depth": "shallow",
            "edit_breadth": "none",
            "response_detail": "brief",
            "evidence_needs": "none",
            "action_authority": "advisory_pause",
        }
    elif readonly:
        gear = "historical_recall" if historical_cue else "question_or_audit"
        axes = {
            "investigation_depth": "thorough"
            if "thorough" in text.lower() or "audit" in text.lower()
            else "standard",
            "edit_breadth": "none",
            "response_detail": "brief" if "brief" in text.lower() else "standard",
            "evidence_needs": "history" if historical_cue else "source",
            "action_authority": "advisory_readonly",
        }
    elif historical_cue and (
        bool(_HISTORICAL_QUESTION_RE.search(text)) or (not deep_cue and not fix_cue)
    ):
        gear = "historical_recall"
        axes = {
            "investigation_depth": "standard",
            "edit_breadth": "none",
            "response_detail": "standard",
            "evidence_needs": "history",
            "action_authority": "advisory_inspect",
        }
    elif deep_cue:
        gear = "deep_build"
        axes = {
            "investigation_depth": "thorough",
            "edit_breadth": "broad",
            "response_detail": "standard",
            "evidence_needs": "mixed" if historical_cue else "source",
            "action_authority": "advisory_execute",
        }
    elif fix_cue:
        gear = "surgical_fix"
        axes = {
            "investigation_depth": "standard",
            "edit_breadth": "narrow",
            "response_detail": "brief",
            "evidence_needs": "tests",
            "action_authority": "advisory_execute",
        }
    else:
        gear = "question_or_audit"
        axes = {
            "investigation_depth": "standard",
            "edit_breadth": "none",
            "response_detail": "standard",
            "evidence_needs": "history" if historical_cue else "source",
            "action_authority": "advisory_inspect",
        }

    return {
        "gear": gear,
        "axes": axes,
        "historical_cue": historical_cue,
        "readonly_cue": readonly,
        "advisory_only": True,
        "meaning_is_permission_grant": False,
    }


def _deterministic_skill_triggers(prompt: str) -> list[dict[str, Any]]:
    """Zero-AI <1ms exact trigger cards matching file extensions or error signatures."""
    if not prompt:
        return []
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for pat, skill_id, reason in _DETERMINISTIC_TRIGGERS:
        m = pat.search(prompt)
        if m and skill_id not in seen:
            seen.add(skill_id)
            plugin = skill_id.split(":", 1)[0]
            hits.append(
                {
                    "skill_id": skill_id,
                    "plugin": plugin,
                    "score": 99.0,
                    "matched_tokens": [m.group(0)[:48]],
                    "trigger_kind": reason,
                    "requires_mcp_plugin": None,
                    "load_hint": f"load_vault_skill(skill_id='{skill_id}')",
                }
            )
    return hits[:2]


def _score_choice_block(
    blk: str,
    fname: str,
    q_tokens: set[str],
    now_iso: str,
    choice_head_re: re.Pattern[str],
) -> tuple[float, dict[str, Any]] | None:
    blk = blk.strip()
    if not blk.startswith("### "):
        return None
    lines = blk.splitlines()
    heading = lines[0][4:].strip()
    lower_blk = blk.lower()
    if (
        "- status: superseded" in lower_blk
        or "- status: expired" in lower_blk
        or "- superseded-by:" in lower_blk
    ):
        return None
    m_vu = re.search(r"(?im)^-\s*Valid-until:\s*(\d{4}-\d{2}-\d{2})", blk)
    if m_vu and m_vu.group(1) < now_iso:
        return None
    overlap = sorted(q_tokens & _domain_tokens(blk))
    if not overlap:
        return None
    is_decision_block = (
        bool(choice_head_re.search(heading)) or "- kind: decision" in lower_blk
    )
    if not is_decision_block and len(overlap) < 2:
        return None
    score = (
        len(overlap) * 2.0
        + (2.5 if is_decision_block else 0.0)
        + (1.0 if fname == "core_memory.md" else 0.0)
    )
    m_obs = re.search(r"(?im)^-\s*Observed-at:\s*(.+)$", blk)
    m_sum = re.search(r"(?im)^-\s*Summary:\s*(.+)$", blk)
    summary = (
        " ".join(m_sum.group(1).split())
        if m_sum
        else " ".join(ln.strip() for ln in lines[1:4] if ln.strip())
    )[:240]
    return (
        score,
        {
            "source": fname,
            "heading": heading[:110],
            "observed_at": m_obs.group(1).strip() if m_obs else "",
            "matched_tokens": overlap[:5],
            "summary": summary,
        },
    )


def _route_choice_memory(prompt: str, repo: Path) -> list[dict[str, Any]]:
    """Episodic 'Recall of Choice': surface prior active owner decisions/tradeoffs on fork prompts."""
    if not prompt or not _CHOICE_DECISION_RE.search(prompt):
        return []
    q_tokens = _domain_tokens(prompt)
    if not q_tokens:
        return []

    mem_dir = repo / ".agents" / "memory"
    candidates: list[tuple[float, dict[str, Any]]] = []
    now_iso = _utc_now()[:10]
    choice_head_re = re.compile(
        r"(?:decision|choice|policy|contract|tradeoff|rule|architecture|parity)", re.I
    )

    for fname in ("core_memory.md", "episodic_memory.md", "project_patterns.md"):
        fpath = mem_dir / fname
        if not fpath.is_file() or fpath.is_symlink():
            continue
        from anisguard.core.adaptive_lod import read_bounded_markdown_tail

        raw = read_bounded_markdown_tail(fpath, 96 * 1024)
        if not raw:
            continue
        for blk in re.split(r"(?m)^(?=###\s+)", raw):
            candidate = _score_choice_block(
                blk, fname, q_tokens, now_iso, choice_head_re
            )
            if candidate is not None:
                candidates.append(candidate)

    candidates.sort(key=lambda pair: (-pair[0], pair[1]["heading"]))
    return [item for _, item in candidates[:2]]


def _has_foreign_plugin_anchor(
    plugin: str,
    prompt_tokens: set[str],
    prompt_lower: str,
) -> bool:
    """Require an explicit domain/plugin-specific anchor before matching a foreign plugin."""
    anchors = _FOREIGN_PLUGIN_ANCHORS.get(plugin)
    if anchors is not None:
        if prompt_tokens & anchors:
            return True
        if plugin in ("google-maps-platform", "google_maps_platform") and re.search(
            r"\bgoogle[\s_-]+maps\b", prompt_lower
        ):
            return True
        if plugin not in ("science", "plugins") and len(plugin) >= 4:
            plug_pat = (
                re.escape(plugin.lower())
                .replace(r"\-", r"[\s_-]+")
                .replace("_", r"[\s_-]+")
            )
            return bool(re.search(rf"\b{plug_pat}\b", prompt_lower))
        return False
    plugin_tokens = _expand_skill_tokens(plugin)
    if plugin_tokens and (prompt_tokens & plugin_tokens):
        return True
    return len(plugin) >= 4 and bool(
        re.search(rf"\b{re.escape(plugin.lower())}\b", prompt_lower)
    )


def _compute_tool_prior_delta(
    tool_priors: dict[str, Any], skill_id: str, name: str
) -> float:
    for key in (skill_id, name):
        entry = tool_priors.get(key)
        if isinstance(entry, (int, float)):
            return max(-4.0, min(4.0, float(entry) * 0.75))
        if isinstance(entry, dict):
            return max(-4.0, min(4.0, float(entry.get("boost", 0.0)) * 2.0))
    return 0.0


def _load_transient_quick_start(
    skill_vault_mod: Any,
    skill_id: str,
    *,
    home_dir: Path | None,
    repo: Path,
    index_path: Path | None,
    degraded_signals: list[str] | None,
) -> str:
    try:
        loaded = skill_vault_mod.load_vault_skill(
            skill_id,
            include_references=False,
            home_dir=home_dir,
            repo_scope=repo,
            index_path=index_path,
        )
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        _record_degraded(degraded_signals, "skill_quick_start", exc)
        return ""
    if loaded.get("status") != "loaded_transient":
        return ""
    body = str(loaded.get("instructions") or "").strip()
    if body.startswith("---"):
        parts = body.split("---", 2)
        if len(parts) == 3:
            body = parts[2].strip()
    return " ".join(body.split())[:MAX_TRANSIENT_SKILL_EXCERPT_BYTES]


def _corpus_score_scale(total_skills: int) -> float:
    """Scale BM25 score thresholds cleanly for smaller skill vaults (< 160 skills)."""
    if total_skills <= 0 or total_skills >= 160:
        return 1.0
    max_idf_ref = math.log(1.0 + 159.5 / 1.5)
    max_idf_cur = math.log(1.0 + (max(2, total_skills) - 0.5) / 1.5)
    return max(0.55, min(1.0, max_idf_cur / max_idf_ref))


def _evaluate_skill_match(
    match: dict[str, Any],
    prompt_tokens: set[str],
    prompt_lower: str,
    tool_priors: dict[str, Any],
    score_scale: float,
) -> dict[str, Any] | None:
    base_score = float(match.get("score") or 0.0)
    skill_id = str(match.get("skill_id") or "")
    plugin = str(match.get("plugin") or "")
    name = str(match.get("name") or "")
    desc = str(match.get("description") or "")
    adj_score = round(
        base_score + _compute_tool_prior_delta(tool_priors, skill_id, name), 3
    )
    if skill_id == "user:antigravity-updater" and (
        "antigravity" not in prompt_lower and "updater" not in prompt_lower
    ):
        return None
    is_foreign = plugin in _FOREIGN_DOMAIN_PLUGINS
    if is_foreign and not _has_foreign_plugin_anchor(
        plugin, prompt_tokens, prompt_lower
    ):
        return None
    overlap = sorted(prompt_tokens & _expand_skill_tokens(f"{name} {plugin} {desc}"))
    exact_plugin = len(plugin) >= 4 and bool(
        re.search(rf"\b{re.escape(plugin.lower())}\b", prompt_lower)
    )
    exact_anchor = exact_plugin or (
        not is_foreign and len(name) >= 5 and name.lower() in prompt_lower
    )
    if not overlap and not exact_anchor:
        return None
    min_score = (
        FOREIGN_PLUGIN_MIN_SCORE if is_foreign and not exact_plugin else SKILL_MIN_SCORE
    ) * score_scale
    if adj_score < min_score or (len(overlap) < 2 and not exact_anchor):
        return None
    return {
        "skill_id": skill_id,
        "plugin": plugin,
        "score": adj_score,
        "matched_tokens": overlap[:5],
        "requires_mcp_plugin": match.get("requires_mcp_plugin"),
        "load_hint": f"load_vault_skill(skill_id='{skill_id}')",
    }


def _route_skills(
    prompt: str,
    repo: Path,
    *,
    home_dir: Path | None = None,
    index_path: Path | None = None,
    learning_state: dict[str, Any] | None = None,
    degraded_signals: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Proactively select top 0-2 vault skills via deterministic trigger cards + zero-noise BM25."""
    det_hits = _deterministic_skill_triggers(prompt)
    if det_hits:
        return det_hits
    prompt_tokens = _expand_skill_tokens(prompt)
    if not prompt_tokens:
        return []
    try:
        from anisguard.core import skill_vault
    except ImportError:
        return []

    try:
        search = skill_vault.search_skill_vault(
            prompt,
            limit=5,
            home_dir=home_dir,
            repo_scope=repo,
            index_path=index_path,
        )
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        _record_degraded(degraded_signals, "skill_vault_search", exc)
        return []

    tool_priors = (
        learning_state.get("tool_priors") or {}
        if isinstance(learning_state, dict)
        else {}
    )
    score_scale = _corpus_score_scale(int(search.get("total_indexed_skills") or 0))
    transient_threshold = TRANSIENT_SNIPPET_MIN_SCORE * score_scale
    selected: list[dict[str, Any]] = []
    prompt_lower = prompt.lower()
    for match in search.get("matches", []):
        item = _evaluate_skill_match(
            match, prompt_tokens, prompt_lower, tool_priors, score_scale
        )
        if item is None:
            continue
        if (
            not selected
            and not match.get("requires_mcp_plugin")
            and match.get("source") != "repo_skill"
            and item.get("plugin") != "repo"
            and item["score"] >= transient_threshold
        ):
            compact = _load_transient_quick_start(
                skill_vault,
                item["skill_id"],
                home_dir=home_dir,
                repo=repo,
                index_path=index_path,
                degraded_signals=degraded_signals,
            )
            if compact:
                item["transient_quick_start"] = compact
        selected.append(item)
        if len(selected) >= 2:
            break
    return selected


def _route_cold_archive(
    prompt: str,
    repo: Path,
    *,
    historical_cue: bool,
    degraded_signals: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Selectively peek and decompress 1-2 Zstd cold-archive factual records on historical cues."""
    if not historical_cue:
        return []
    try:
        import cold_archive
    except ImportError:
        return []
    try:
        res = cold_archive.search_cold_archive(
            repo,
            prompt,
            limit=2,
            exclude_superseded=True,
            exclude_procedural=True,
            min_score=2.2,
            min_domain_overlap=2,
        )
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        _record_degraded(degraded_signals, "cold_archive_search", exc)
        return []
    hits: list[dict[str, Any]] = []
    used_bytes = 0
    for m in res.get("matches", [])[:2]:
        raw_body = str(m.get("body") or m.get("summary") or "")
        if not cold_archive.is_hook_safe_cold_record(
            m, raw_body, exclude_superseded=True, exclude_procedural=True
        ):
            continue
        body = " ".join(raw_body.split())
        # Strip leading markdown heading markers so recalled archive text reads as factual data.
        body = re.sub(r"^#{1,6}\s+", "", body)
        snippet = body[:420]
        entry = {
            "id": str(m.get("id") or ""),
            "heading": re.sub(r"^#{1,6}\s+", "", str(m.get("heading") or ""))[:120],
            "observed_at": str(m.get("observed_at") or ""),
            "valid_until": m.get("valid_until"),
            "score": round(float(m.get("score") or 0.0), 2),
            "historical_data_only": True,
            "snippet": snippet,
        }
        entry_bytes = len(json.dumps(entry, ensure_ascii=False).encode("utf-8"))
        if used_bytes + entry_bytes > MAX_COLD_EXCERPT_BYTES:
            break
        used_bytes += entry_bytes
        hits.append(entry)
    return hits


def _route_linked_workspaces(
    prompt: str,
    repo: Path,
    *,
    degraded_signals: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Flag configured peer workspaces mentioned in the prompt (read-only boundary preserved)."""
    try:
        from anisguard.core import storage_layout
    except ImportError:
        return []
    try:
        cfg = storage_layout.read_linked_workspaces(repo)
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        _record_degraded(degraded_signals, "linked_workspaces", exc)
        return []
    prompt_norm = re.sub(r"[^a-z0-9]+", "", (prompt or "").lower())
    if not prompt_norm:
        return []
    mentions: list[dict[str, Any]] = []
    for peer in cfg.get("linked_workspaces", []):
        name = str(peer.get("name") or "")
        name_norm = re.sub(r"[^a-z0-9]+", "", name.lower())
        if name_norm and len(name_norm) >= 4 and name_norm in prompt_norm:
            mentions.append(
                {
                    "name": name,
                    "path": peer.get("path"),
                    "access": peer.get("access", "read_only"),
                    "exists": bool(peer.get("exists", False)),
                }
            )
    return mentions[:3]


def _recommend_broker_tools(
    repo: Path, prompt: str, degraded_signals: list[str] | None
) -> list[str]:
    tools: list[str] = []
    try:
        import capability_broker

        rec = capability_broker.recommend_turn_capabilities(
            repo,
            prompt,
            limit=4,
        )
        for item in rec.get("recommended_tools", [])[:4]:
            if isinstance(item, dict) and (item.get("name") or item.get("tool")):
                tools.append(str(item.get("name") or item.get("tool")))
            elif isinstance(item, str):
                tools.append(item)
    except (ImportError, OSError, ValueError, RuntimeError, KeyError) as exc:
        _record_degraded(degraded_signals, "capability_broker", exc)
    return tools


def _rank_boosted_paths(
    prompt: str, learning_state: dict[str, Any] | None
) -> list[dict[str, Any]]:
    if not isinstance(learning_state, dict):
        return []
    p_tokens = _domain_tokens(prompt) | set(_FILE_REF_RE.findall(prompt))
    raw_paths = learning_state.get("path_boosts") or {}
    scored_paths: list[tuple[float, str, float]] = []
    for rel_path, info in raw_paths.items():
        if isinstance(info, (int, float)):
            boost = float(info)
        elif isinstance(info, dict):
            boost = float(info.get("boost", 0.0))
        else:
            continue
        if boost <= 0.0:
            continue
        path_tokens = _domain_tokens(rel_path) | {Path(rel_path).name.lower()}
        overlap = len(p_tokens & path_tokens)
        scored_paths.append(((10.0 * overlap) + boost, rel_path, round(boost, 3)))
    scored_paths.sort(key=lambda t: (-t[0], t[1]))
    return [
        {"path": rel_path, "boost": boost} for _, rel_path, boost in scored_paths[:4]
    ]


def _route_tools_and_paths(
    prompt: str,
    repo: Path,
    learning_state: dict[str, Any] | None,
    *,
    degraded_signals: list[str] | None = None,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Pull fast tool recommendations + prompt-relevant Unified Learning boosted paths."""
    return (
        _recommend_broker_tools(repo, prompt, degraded_signals),
        _rank_boosted_paths(prompt, learning_state),
    )


def _extract_packet_fingerprints(
    packet: str | None,
) -> tuple[str, list[tuple[str, int]]]:
    """Hash the full packet and individual JSON/markdown blocks to detect multi-turn repeats."""
    if not packet:
        return "", []
    full_sha = hashlib.sha256(packet.encode("utf-8")).hexdigest()[:16]
    chunks: list[tuple[str, int]] = []
    # Split packet by paragraph/section headings or JSON blocks of >= 120 bytes
    for block in re.split(r"\n{2,}", packet):
        b = block.strip()
        if len(b) >= 120:
            raw = b.encode("utf-8")
            chunks.append((hashlib.sha256(raw).hexdigest()[:16], len(raw)))
    return full_sha, chunks[:80]


def _load_rank_features_and_query_sha(
    repo: Path,
    *,
    read_only: bool,
    degraded_signals: list[str] | None,
) -> tuple[dict[str, list[float]], str]:
    """Load exact 8-float C++ rank feature telemetry and aligned query_sha256 from gem-core."""
    feat_path = repo / ".agents" / "working" / "last-rank-features-v1.json"
    if not feat_path.exists() and not feat_path.is_symlink():
        return {}, ""
    raw_feat, _, had_corruption = _load_json_state(
        feat_path,
        validator=lambda d: isinstance(d, dict) and isinstance(d.get("items"), list),
        default={"items": []},
        stage="rank_features_load",
        read_only=read_only,
        degraded_signals=degraded_signals,
    )
    if had_corruption:
        return {}, ""
    current_features: dict[str, list[float]] = {}
    qsha = str(raw_feat.get("query_sha256") or "").strip()[:64]
    try:
        for entry in raw_feat.get("items", [])[:12]:
            if not isinstance(entry, dict):
                continue
            ep = str(entry.get("path") or "").strip()
            fv = entry.get("features")
            if ep and isinstance(fv, list) and len(fv) == 8:
                current_features[ep] = [float(x) for x in fv]
    except (TypeError, ValueError) as exc:
        _record_degraded(degraded_signals, "rank_features_load", exc)
        _preserve_corrupt_json(feat_path, type(exc).__name__, read_only=read_only)
        return {}, ""
    return current_features, qsha


def _load_rank_features(
    repo: Path,
    *,
    read_only: bool,
    degraded_signals: list[str] | None,
) -> dict[str, list[float]]:
    feats, _ = _load_rank_features_and_query_sha(
        repo, read_only=read_only, degraded_signals=degraded_signals
    )
    return feats


def _compute_chunk_delta(
    packet: str | None, seen_chunks: dict[str, int], turn_num: int
) -> tuple[dict[str, int], dict[str, Any]]:
    full_sha, chunks = _extract_packet_fingerprints(packet)
    repeated_count = repeated_bytes = new_count = new_bytes = 0
    first_seen_turn: int | None = None
    for ch_sha, ch_len in chunks:
        if ch_sha in seen_chunks:
            repeated_count += 1
            repeated_bytes += ch_len
            prev_t = int(seen_chunks[ch_sha])
            if first_seen_turn is None or prev_t < first_seen_turn:
                first_seen_turn = prev_t
        else:
            new_count += 1
            new_bytes += ch_len
            seen_chunks[ch_sha] = turn_num
    if len(seen_chunks) > 200:
        seen_chunks = dict(sorted(seen_chunks.items(), key=lambda kv: kv[1])[-200:])
    total_chunk_bytes = repeated_bytes + new_bytes
    new_ratio = (
        round(new_bytes / total_chunk_bytes, 3) if total_chunk_bytes > 0 else 1.0
    )
    delta_note = (
        f"Turn {turn_num}: ~{repeated_bytes:,} B of continuity/evidence already delivered "
        f"(first seen turn {first_seen_turn or 1}); focus on delta ({new_count} new block(s))."
        if turn_num > 1 and repeated_bytes >= 2048
        else None
    )
    return seen_chunks, {
        "session_turn": turn_num,
        "packet_sha": full_sha,
        "repeated_blocks": repeated_count,
        "new_blocks": new_count,
        "est_repeated_bytes": repeated_bytes,
        "new_evidence_ratio": new_ratio,
        "delta_note": delta_note,
    }


def _evaluate_fix_loop(recent: list[dict[str, Any]]) -> dict[str, Any]:
    consecutive_fix = 0
    for item in reversed(recent):
        if item.get("gear") == "surgical_fix" or item.get("loop_cue"):
            consecutive_fix += 1
        else:
            break
    loop_detected = False
    loop_reason = ""
    if len(recent) >= 3:
        last3 = recent[-3:]
        t_sets = [set(x.get("tokens") or []) for x in last3]
        f_sets = [set(x.get("files") or []) for x in last3]
        shared_files = sorted(f_sets[0] & f_sets[1] & f_sets[2]) if all(f_sets) else []
        overlaps = [
            len(prev_set & t_sets[-1]) / len(prev_set | t_sets[-1])
            if (prev_set | t_sets[-1])
            else 0.0
            for prev_set in t_sets[:-1]
        ]
        high_topic_repeat = bool(overlaps) and min(overlaps) >= 0.45
        loop_cues_count = sum(1 for x in last3 if x.get("loop_cue"))
        if shared_files and consecutive_fix >= 3:
            loop_detected = True
            loop_reason = (
                f"3+ consecutive fix turns targeting {', '.join(shared_files)}."
            )
        elif high_topic_repeat and (consecutive_fix >= 3 or loop_cues_count >= 2):
            loop_detected = True
            loop_reason = "3 consecutive turns repeating the same failure/retry topic."
    return {
        "loop_detected": loop_detected,
        "consecutive_fix_turns": consecutive_fix,
        "reason": loop_reason,
        "recovery_hint": (
            "Pause edits, run `python3 scripts/spot_check_ritual.py` or inspect `git diff` / last verified checkpoint before applying another patch."
            if loop_detected
            else ""
        ),
    }


def _track_delta_and_loops(
    repo: Path,
    session_id: str,
    prompt: str,
    gear_name: str,
    packet: str | None,
    *,
    read_only: bool = False,
    degraded_signals: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Track per-session continuity deltas and detect 3+ turn stuck fix loops."""
    state_path = (
        repo / ".agents" / "working" / "ordinary-activity" / "session-delta-v1.json"
    )
    state, can_write_state, _ = _load_json_state(
        state_path,
        validator=lambda d: (
            isinstance(d, dict)
            and isinstance(d.get("sessions"), dict)
            and d.get("schema_version", 1) == 1
        ),
        default={"schema_version": 1, "sessions": {}},
        stage="session_delta_load",
        read_only=read_only,
        degraded_signals=degraded_signals,
    )

    sessions: dict[str, Any] = state["sessions"]
    sess = (
        sessions.get(session_id)
        if isinstance(sessions.get(session_id), dict)
        else {
            "turn_count": 0,
            "seen_chunks": {},
            "recent_turns": [],
            "updated_at": _utc_now(),
        }
    )

    turn_num = int(sess.get("turn_count", 0)) + 1
    seen_chunks, delta_info = _compute_chunk_delta(
        packet, dict(sess.get("seen_chunks") or {}), turn_num
    )

    p_tokens = sorted(_domain_tokens(prompt))[:24]
    file_refs = sorted(set(_FILE_REF_RE.findall(prompt)))[:8]
    recent = list(sess.get("recent_turns") or [])[-(MAX_HISTORY_TURNS - 1) :]
    recent.append(
        {
            "turn": turn_num,
            "gear": gear_name,
            "tokens": p_tokens,
            "files": file_refs,
            "loop_cue": bool(_LOOP_CUE_RE.search(prompt)),
        }
    )
    loop_info = _evaluate_fix_loop(recent)

    retrieved_paths = [
        m.strip()
        for m in re.findall(r"^### Evidence:\s+`([^`]+)`", packet or "", re.MULTILINE)
    ][:10]
    current_features, rank_qsha = (
        _load_rank_features_and_query_sha(
            repo, read_only=read_only, degraded_signals=degraded_signals
        )
        if retrieved_paths
        else ({}, "")
    )
    prior_retrieved = list(sess.get("last_retrieved_paths") or [])
    prior_features = (
        sess.get("last_retrieved_features")
        if isinstance(sess.get("last_retrieved_features"), dict)
        else None
    )
    prior_query_sha = str(sess.get("last_query_sha256") or "").strip()[:64]
    current_query_sha = (
        rank_qsha or hashlib.sha256((prompt or "").encode("utf-8")).hexdigest()[:64]
    )
    implicit_pdgd: dict[str, Any] | None = (
        _apply_behavioral_turn_feedback(
            repo,
            prompt=prompt,
            gear_name=gear_name,
            file_refs=file_refs,
            prior_retrieved=prior_retrieved,
            prior_features=prior_features,
            session_id=session_id,
            query_sha256=prior_query_sha or current_query_sha,
            degraded_signals=degraded_signals,
        )
        if (not read_only and session_id and prior_retrieved)
        else None
    )

    if not read_only and session_id and can_write_state:
        updated_sess = dict(sess)
        updated_sess.update(
            {
                "turn_count": turn_num,
                "seen_chunks": seen_chunks,
                "recent_turns": recent,
                "last_retrieved_paths": retrieved_paths or prior_retrieved,
                "last_retrieved_features": current_features or (prior_features or {}),
                "last_query_sha256": current_query_sha
                if retrieved_paths
                else prior_query_sha,
                "updated_at": _utc_now(),
            }
        )
        _persist_session_delta_locked(
            state_path,
            session_id,
            updated_sess,
            degraded_signals=degraded_signals,
        )

    if implicit_pdgd is not None:
        delta_info["implicit_pdgd"] = implicit_pdgd
    return delta_info, loop_info


def _persist_session_delta_locked(
    state_path: Path,
    session_id: str,
    updated_sess: dict[str, Any],
    *,
    degraded_signals: list[str] | None,
) -> None:
    try:
        from anisguard.core import token_budget as _tb

        lock_ctx = _tb.advisory_file_lock(state_path.with_name(".session-delta.lock"))
    except ImportError:
        # silent-fallback-allow: standalone minimal fixture without token_budget helper
        import contextlib

        lock_ctx = contextlib.nullcontext()
    try:
        with lock_ctx:
            latest, can_write_latest, _ = _load_json_state(
                state_path,
                validator=lambda d: (
                    isinstance(d, dict)
                    and isinstance(d.get("sessions"), dict)
                    and d.get("schema_version", 1) == 1
                ),
                default={"schema_version": 1, "sessions": {}},
                stage="session_delta_reload",
                read_only=False,
                degraded_signals=degraded_signals,
            )
            if not can_write_latest:
                return
            latest_sessions: dict[str, Any] = latest["sessions"]
            latest_sessions.pop(session_id, None)
            latest_sessions[session_id] = updated_sess
            while len(latest_sessions) > MAX_TRACKED_SESSIONS:
                latest_sessions.pop(next(iter(latest_sessions)))
            _atomic_write_json(state_path, latest)
    except OSError as exc:
        _record_degraded(degraded_signals, "session_delta_write", exc)
        sys.stderr.write(f"[turn_router] could not persist {state_path}: {exc}\n")


def _collect_observed_used_paths(
    repo: Path,
    file_refs: list[str],
    *,
    session_id: str | None = None,
) -> tuple[list[str], bool]:
    """Collect verified session-scoped file usage (explicit prompt refs + hook observations).

    Pre-existing dirty git diff files are deliberately excluded so unrelated worktree
    changes are never auto-credited as successful retrieval outcomes.
    """
    used: list[str] = list(file_refs)
    has_observed_edit = False
    clean_sid = str(session_id or "").strip()
    obs_file = repo / ".agents" / "working" / "hook-observations-v1.jsonl"
    if obs_file.is_file() and not obs_file.is_symlink():
        cutoff = time.time() - 900.0
        for raw_ln in obs_file.read_text(
            encoding="utf-8", errors="replace"
        ).splitlines()[-30:]:
            try:
                rec = json.loads(raw_ln)
            except json.JSONDecodeError:
                continue
            if not isinstance(rec, dict) or float(rec.get("ts_epoch") or 0) < cutoff:
                continue
            rec_sid = str(rec.get("session_id") or "").strip()
            if clean_sid and rec_sid and rec_sid != "unknown" and rec_sid != clean_sid:
                continue
            rec_paths = [
                p.strip()
                for p in (rec.get("paths") or [])
                if isinstance(p, str) and p.strip()
            ]
            if rec_paths:
                used.extend(rec_paths)
                if rec.get("is_edit"):
                    has_observed_edit = True
    return list(dict.fromkeys(used)), has_observed_edit


def _propagate_secondary_outcomes(
    repo: Path,
    *,
    prompt: str,
    gear_name: str,
    prior_retrieved: list[str],
    used_unique: list[str],
    is_edit: bool = False,
    degraded_signals: list[str] | None,
) -> None:
    try:
        from anisguard.core import repository_library as _rl

        _rl.record_observed_usage(
            str(repo),
            query_text=prompt,
            emitted_paths=prior_retrieved,
            used_paths=used_unique,
            evidence_class="observed_edit" if is_edit else "observed_read",
            evidence_note="turn_router behavioral retrieval feedback",
        )
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        _record_degraded(degraded_signals, "sqlite_usage_record", exc)
    try:
        from anisguard.controller import context_controller_circuit as _cc_circuit

        _cc_circuit.record_tier_outcome_row(
            repo,
            prompt=prompt,
            gear=gear_name,
            touched_paths=used_unique,
            recompile=True,
        )
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        _record_degraded(degraded_signals, "tier_circuit_update", exc)
    if is_edit and len(used_unique) >= 2:
        try:
            from anisguard.core import hela_graph as _hg

            _hg.reinforce_coedit_files(repo, used_unique)
        except (ImportError, OSError, ValueError, RuntimeError) as exc:
            _record_degraded(degraded_signals, "hela_coedit_reinforce", exc)


def _apply_behavioral_turn_feedback(
    repo: Path,
    *,
    prompt: str,
    gear_name: str,
    file_refs: list[str],
    prior_retrieved: list[str],
    prior_features: dict[str, Any] | None,
    session_id: str | None = None,
    query_sha256: str | None = None,
    degraded_signals: list[str] | None,
) -> dict[str, Any] | None:
    try:
        used_unique, has_observed_edit = _collect_observed_used_paths(
            repo, file_refs, session_id=session_id
        )
        if not used_unique:
            return None
        import unified_learning as _ul

        qsha = (
            str(query_sha256 or "").strip()[:64]
            or hashlib.sha256((prompt or "").encode("utf-8")).hexdigest()[:64]
        )
        res = _ul.record_implicit_retrieval_feedback(
            repo,
            retrieved_paths=prior_retrieved,
            used_paths=used_unique,
            feature_map=prior_features,
            source="turn_router_implicit",
            query_sha256=qsha,
            is_edit=has_observed_edit,
        )
        if res.get("status") != "recorded":
            return None
        _propagate_secondary_outcomes(
            repo,
            prompt=prompt,
            gear_name=gear_name,
            prior_retrieved=prior_retrieved,
            used_unique=used_unique,
            is_edit=has_observed_edit,
            degraded_signals=degraded_signals,
        )
        return {
            "event_id": res.get("event_id"),
            "pairs": res.get("pairs", 0),
            "feature_source": res.get("feature_source", "proxy"),
        }
    except (
        ImportError,
        OSError,
        ValueError,
        RuntimeError,
        KeyError,
    ) as exc:
        _record_degraded(degraded_signals, "implicit_pdgd_feedback", exc)
        return None


def _route_tier_circuit(
    repo: Path, prompt: str, gear: dict[str, Any], degraded_signals: list[str]
) -> dict[str, Any] | None:
    try:
        from anisguard.controller import context_controller_circuit as _cc_circuit

        return _cc_circuit.infer_tier_allocation(
            repo, prompt, gear=str(gear.get("gear") or ""), is_turn1=False
        )
    except (ImportError, OSError, ValueError, RuntimeError, KeyError) as exc:
        _record_degraded(degraded_signals, "tier_circuit_infer", exc)
        return None


def _persist_route_trace(
    repo: Path, trace: dict[str, Any], degraded_signals: list[str]
) -> None:
    try:
        import cold_archive as _cold_archive

        pack_res = _cold_archive.auto_pack_archival_if_needed(repo)
        if pack_res.get("packed"):
            trace["cold_archive_autopack"] = {
                "archival_bytes_before": pack_res.get("archival_bytes_before"),
                "archival_bytes_after": pack_res.get("archival_bytes_after"),
                "cold_records_total": pack_res.get("cold_records_total"),
            }
        elif str(pack_res.get("status") or "").startswith("refused_") and (
            pack_res.get("status") != "refused_observer_mode"
        ):
            degraded_signals.append(
                f"cold_archive_autopack:{pack_res.get('error_code') or pack_res.get('status')}"
            )
            _LOG.warning(
                "cold archive auto-pack refused (%s): %s",
                pack_res.get("error_code") or pack_res.get("status"),
                pack_res.get("reason") or "",
            )
    except (ImportError, OSError, ValueError, RuntimeError, KeyError) as exc:
        _record_degraded(degraded_signals, "cold_archive_autopack", exc)
    route_path = repo / ".agents" / "working" / "last-turn-route-v1.json"
    can_write_route = True
    if route_path.exists() or route_path.is_symlink():
        _, can_write_route, _ = _load_json_state(
            route_path,
            validator=lambda d: isinstance(d, dict),
            default={},
            stage="last_turn_route_precheck",
            read_only=False,
            degraded_signals=degraded_signals,
        )
    if degraded_signals:
        trace["degraded_signals"] = degraded_signals
    if can_write_route:
        try:
            _atomic_write_json(route_path, trace)
        except OSError as exc:
            _LOG.warning(
                "turn_router could not persist last-turn-route-v1.json: %s", exc
            )
            sys.stderr.write(f"[turn_router] could not persist {route_path}: {exc}\n")


def route_turn(
    repo_scope: str | Path,
    prompt: str,
    *,
    session_id: str = "",
    host: str = "antigravity",
    packet: str | None = None,
    read_only: bool = False,
    home_dir: str | Path | None = None,
    skill_index_path: str | Path | None = None,
) -> dict[str, Any]:
    """Run proactive cognitive routing for one user turn and persist live telemetry."""
    started = time.perf_counter()
    repo = Path(repo_scope).resolve()
    home = Path(home_dir).resolve() if home_dir is not None else None
    idx_path = (
        Path(skill_index_path).resolve() if skill_index_path is not None else None
    )
    gear = classify_cognitive_gear(prompt)
    degraded_signals: list[str] = []
    tier_circuit_alloc = _route_tier_circuit(repo, prompt, gear, degraded_signals)

    learning_state = None
    try:
        import unified_learning

        learning_state = unified_learning.load_state(repo)
    except (ImportError, OSError, ValueError, RuntimeError, KeyError) as exc:
        _record_degraded(degraded_signals, "unified_learning_load", exc)

    recommended_skills = _route_skills(
        prompt,
        repo,
        home_dir=home,
        index_path=idx_path,
        learning_state=learning_state,
        degraded_signals=degraded_signals,
    )
    allow_cold = bool(gear["historical_cue"]) and (
        True
        if tier_circuit_alloc is None
        else bool(tier_circuit_alloc.get("allow_cold_archive", True))
    )
    cold_hits = _route_cold_archive(
        prompt, repo, historical_cue=allow_cold, degraded_signals=degraded_signals
    )
    linked_peers = _route_linked_workspaces(
        prompt, repo, degraded_signals=degraded_signals
    )
    pending_liaison = _route_pending_liaison(repo, host)
    prior_choices = _route_choice_memory(prompt, repo)
    recommended_tools, boosted_paths = _route_tools_and_paths(
        prompt, repo, learning_state, degraded_signals=degraded_signals
    )
    delta_info, loop_info = _track_delta_and_loops(
        repo,
        session_id or "ephemeral",
        prompt,
        gear["gear"],
        packet,
        read_only=read_only,
        degraded_signals=degraded_signals,
    )

    raw_preview = " ".join((prompt or "").split())[:140]
    try:
        from anisguard.core import secret_guard as _sg

        safe_preview = _sg.redact_text(raw_preview)
    except ImportError:
        # silent-fallback-allow: minimal runtime without secret_guard
        safe_preview = raw_preview

    trace = {
        "schema_version": ROUTE_SCHEMA_VERSION,
        "timestamp": _utc_now(),
        "repo_scope": str(repo),
        "session_id": session_id,
        "host": host,
        "latency_ms": round((time.perf_counter() - started) * 1000.0, 2),
        "prompt_preview": safe_preview,
        "cognitive_gear": gear,
        "recommended_skills": recommended_skills,
        "recommended_tools": recommended_tools,
        "prior_owner_choices": prior_choices,
        "cold_archive_hits": cold_hits,
        "linked_peer_mentions": linked_peers,
        "pending_liaison_handoffs": pending_liaison,
        "unified_learning_top_paths": boosted_paths,
        "tier_circuit": (
            {
                "version": str(tier_circuit_alloc.get("version") or "")[:12],
                "observed_rows": int(tier_circuit_alloc.get("observed_rows") or 0),
                "training_qualification": str(
                    tier_circuit_alloc.get("training_qualification") or ""
                ),
                "active_tiers": list(tier_circuit_alloc.get("active_tiers") or []),
                "probabilities": dict(tier_circuit_alloc.get("probabilities") or {}),
            }
            if tier_circuit_alloc is not None
            else None
        ),
        "delta": delta_info,
        "loop_breaker": loop_info,
    }
    if not read_only:
        _persist_route_trace(repo, trace, degraded_signals)
    elif degraded_signals:
        trace["degraded_signals"] = degraded_signals
    return trace


_PASSIVE_DIRECTIVE_AXES = frozenset(
    {"edit_breadth", "action_authority", "response_detail"}
)


def _route_pending_liaison(repo: Path, host: str) -> dict[str, Any] | None:
    try:
        from anisguard.core import liaison_learning_bridge as _llb

        return _llb.read_pending_liaison_badge(repo, host)
    except (ImportError, OSError, ValueError):
        # silent-fallback-allow: optional Liaison board metadata badge in minimal fixtures
        return None


def _trim_route_payload(payload: dict[str, Any]) -> str:
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(text.encode("utf-8")) <= MAX_ROUTE_BLOCK_BYTES:
        return text
    for skill in payload.get("skill_vault_matches") or []:
        skill.pop("transient_quick_start", None)
    for hit in payload.get("cold_archive_recall") or []:
        hit["snippet"] = str(hit.get("snippet", ""))[:180]
    pending = payload.get("pending_liaison_handoffs")
    if isinstance(pending, dict) and isinstance(pending.get("items"), list):
        pending["items"] = pending["items"][:1]
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def render_compact_route_block(trace: dict[str, Any]) -> str:
    """Format a compact, non-directive factual metadata payload for hook injection."""
    gear = trace.get("cognitive_gear") or {}
    raw_axes = gear.get("axes") if isinstance(gear.get("axes"), dict) else {}
    factual_axes = {
        k: v for k, v in raw_axes.items() if k not in _PASSIVE_DIRECTIVE_AXES
    }
    payload: dict[str, Any] = {
        "advisory_only": True,
        "meaning_is_permission_grant": False,
        "gear": gear.get("gear", "question_or_audit"),
    }
    if factual_axes:
        payload["axes"] = factual_axes
    tc = trace.get("tier_circuit")
    if isinstance(tc, dict) and tc.get("active_tiers"):
        payload["tier_circuit"] = {
            "rows": int(tc.get("observed_rows") or 0),
            "tiers": list(tc.get("active_tiers") or [])[:6],
        }
    for src_key, dst_key in (
        ("recommended_skills", "skill_vault_matches"),
        ("prior_owner_choices", "prior_owner_choices"),
        ("cold_archive_hits", "cold_archive_recall"),
        ("linked_peer_mentions", "linked_workspaces"),
        ("pending_liaison_handoffs", "pending_liaison_handoffs"),
    ):
        if trace.get(src_key):
            payload[dst_key] = trace[src_key]
    delta = trace.get("delta") or {}
    if delta.get("delta_note"):
        payload["delta_note"] = delta["delta_note"]
    lb = trace.get("loop_breaker") or {}
    if lb.get("loop_detected"):
        payload["loop_alert"] = {
            "loop_detected": True,
            "reason": lb.get("reason", ""),
            "recovery_hint": lb.get("recovery_hint", ""),
        }
    return _trim_route_payload(payload)


def read_last_turn_route(repo_scope: str | Path) -> dict[str, Any]:
    """Read the most recent persisted turn route trace for the UI/side-pane."""
    path = (
        Path(repo_scope).resolve() / ".agents" / "working" / "last-turn-route-v1.json"
    )
    if not path.exists() and not path.is_symlink():
        return {
            "present": False,
            "message": "No routed turn recorded yet in this repository.",
        }
    data, _, had_corruption = _load_json_state(
        path,
        validator=lambda d: isinstance(d, dict),
        default={},
        stage="last_turn_route_read",
        read_only=True,
    )
    if not had_corruption:
        data["present"] = True
        return data
    return {
        "present": False,
        "corrupt": True,
        "message": "Could not read last-turn-route-v1.json.",
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Test AnisGuard Proactive Cognitive Turn Router"
    )
    parser.add_argument("--repo", default=".")
    parser.add_argument("--session", default="cli-test")
    parser.add_argument("--read-only", action="store_true")
    parser.add_argument("prompt", nargs="+")
    ns = parser.parse_args()
    result = route_turn(
        ns.repo,
        " ".join(ns.prompt),
        session_id=ns.session,
        read_only=ns.read_only,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
