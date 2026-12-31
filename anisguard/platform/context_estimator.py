"""Aggregate-only local context footprint estimates.

This module never claims provider billing or observed prompt usage. It measures
only repository text that gem-core is eligible to index, detected instruction
surfaces, and the configured maximum evidence-packet size.
"""

from __future__ import annotations

import math
import os
import time
from pathlib import Path

from anisguard_contract import (
    EVIDENCE_PACKET_DEFAULT_PERCENT,
    EVIDENCE_PACKET_OUTER_ENVELOPE_ALLOWANCE_BYTES,
    EVIDENCE_PACKET_PROFILES,
)

INDEXABLE_EXTENSIONS = {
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

SKIP_DIRECTORIES = {
    ".git",
    "node_modules",
    "dist",
    "build",
    "bin",
    "obj",
    "out",
    "cache",
    "cachedconfigurations",
    "cacheddata",
    "cachedextensionvsixs",
    "cachedprofilesdata",
    "code cache",
    "gpucache",
    "dips",
    "local storage",
    "session storage",
    "__pycache__",
    ".vscode-test",
}

EXCLUDED_FILENAMES = {
    "boot_sequence.md",
    "session_handoff.md",
    "source_of_truth.md",
    "peer_workstation_guide.md",
    "master_manifest.md",
    "missing_code_sweep.txt",
    "routing_source_of_truth.txt",
    "full_build_source_of_truth.txt",
    "workspace_shield_source_of_truth.txt",
}

CURATED_MEMORY_FILENAMES = {
    "project_genesis.md",
    "core_memory.md",
    "episodic_memory.md",
    "archival_memory.md",
    "project_patterns.md",
    "pattern_archive.md",
    "global_core.md",
    "global_archival.md",
}

_GENERATED_TOP_DIRS = {
    "test-results",
    "playwright-report",
    "blob-report",
    "release-bundle",
}

_GENERATED_AGENTS_SUBDIRS = {
    "experimental-controller",
    "library",
    "repository-library-control",
    "assessment",
    "runtime",
    "recovery",
    "backups",
    "receipts",
    "cache",
    "tmp",
}

_GENERATED_AGENTS_WORKING_SUBDIRS = {
    "receipts",
    "ordinary-activity",
    "liaison-receipts-v1",
    "liaison-host-v1",
    "conversation-insight-receipts",
    "live-settings-consumers",
}

_LOGS_CAPTURED_DIRS = {
    "rollback",
    "native-mcp-startup-repair",
    "native-runtime",
    "extensions",
    "isolated-extensions",
    "isolated-editor-profile",
    "test-profile",
    "owner-state-backup",
}


def estimate_token_range(character_count: int) -> dict[str, int]:
    """Return a tokenizer-independent local range, never a billing value."""
    return {
        "lower": math.ceil(max(0, character_count) / 4),
        "upper": math.ceil(max(0, character_count) / 3),
    }


def context_budget(percent: int) -> dict[str, int | str]:
    bounded = max(0, min(100, int(percent)))
    for profile in EVIDENCE_PACKET_PROFILES:
        if profile["range_min"] <= bounded <= profile["range_max"]:
            max_bytes = profile["max_bytes"]
            max_response_bytes = (
                max_bytes + EVIDENCE_PACKET_OUTER_ENVELOPE_ALLOWANCE_BYTES
            )
            return {
                "percent": bounded,
                "profile": profile["id"],
                "mode": profile["label"],
                "max_bytes": max_bytes,
                "max_response_bytes": max_response_bytes,
                "envelope_allowance_bytes": (
                    EVIDENCE_PACKET_OUTER_ENVELOPE_ALLOWANCE_BYTES
                ),
                "max_focus_files": profile["max_files"],
                "max_candidates": profile["max_candidates"],
                "max_lines": profile["max_lines"],
                "estimated_tokens": estimate_token_range(max_response_bytes),
            }
    raise AssertionError("context budget table is incomplete")


def _skip_directory(name: str) -> bool:
    lower = name.lower()
    if lower in SKIP_DIRECTORIES:
        return True
    if name.startswith(".") and name != ".agents":
        return True
    return "venv" in lower or lower == "env" or "-env" in lower or "_env" in lower


def _skip_generated_relative_path(parts: list[str]) -> bool:
    first = parts[0]
    if first in _GENERATED_TOP_DIRS:
        return True
    if (
        first == "runtime"
        and len(parts) >= 2
        and parts[1] in ("releases", "qualifications")
    ):
        return True
    if first == ".agents" and len(parts) >= 2:
        if parts[1] in _GENERATED_AGENTS_SUBDIRS:
            return True
        if (
            parts[1] == "working"
            and len(parts) >= 3
            and parts[2] in _GENERATED_AGENTS_WORKING_SUBDIRS
        ):
            return True
    if any(
        parts[idx] == "anisguard-runtime" and parts[idx + 1] == "versions"
        for idx in range(len(parts) - 1)
    ):
        return True
    return "logs" in parts and (
        parts[-1] in _LOGS_CAPTURED_DIRS or parts[-1].startswith("rollback-")
    )


def _skip_indexed_directory(candidate: Path, root: Path) -> bool:
    """Mirror gem-core's shouldSkipIndexedDirectory exclusion boundary."""
    if _skip_directory(candidate.name):
        return True
    try:
        relative = candidate.relative_to(root)
    except ValueError:
        return True
    parts = [part.lower() for part in relative.parts]
    if not parts:
        return False
    if _skip_generated_relative_path(parts):
        return True
    asar = candidate / "resources" / "app.asar"
    licenses = candidate / "LICENSES.chromium.html"
    try:
        return (
            not asar.is_symlink()
            and not licenses.is_symlink()
            and asar.is_file()
            and licenses.is_file()
        )
    except OSError:
        return False


def _eligible_file(path: Path) -> bool:
    lower_name = path.name.lower()
    if path.suffix.lower() not in INDEXABLE_EXTENSIONS:
        return False
    if lower_name in EXCLUDED_FILENAMES:
        return False
    normalized = path.as_posix().lower()
    if "/.gemini/config/gem_memory/" in normalized:
        return False
    if "/.agents/memory/" in normalized:
        return lower_name in CURATED_MEMORY_FILENAMES
    return True


def _count_text(path: Path) -> tuple[int, int]:
    try:
        raw = path.read_bytes()
        return len(raw), len(raw.decode("utf-8", errors="ignore"))
    except OSError:
        return 0, 0


def measure_indexable_corpus(
    repo: str | os.PathLike[str],
    *,
    max_directories: int = 5000,
    max_seconds: float = 5.0,
) -> dict[str, object]:
    root = Path(repo).resolve()
    files = 0
    byte_count = 0
    character_count = 0
    directories_seen = 0
    truncated = False
    started = time.monotonic()
    for current, directories, filenames in os.walk(root, followlinks=False):
        directories_seen += 1
        if (
            directories_seen > max_directories
            or time.monotonic() - started > max_seconds
        ):
            directories[:] = []
            truncated = True
            break
        current_path = Path(current)
        directories[:] = [
            name
            for name in directories
            if not (current_path / name).is_symlink()
            and not _skip_indexed_directory(current_path / name, root)
        ]
        for filename in filenames:
            path = current_path / filename
            if path.is_symlink() or not _eligible_file(path):
                continue
            file_bytes, characters = _count_text(path)
            if file_bytes == 0 and characters == 0:
                continue
            files += 1
            byte_count += file_bytes
            character_count += characters
    return {
        "files": files,
        "bytes": byte_count,
        "characters": character_count,
        "estimated_tokens": estimate_token_range(character_count),
        "directories_scanned": directories_seen,
        "scan_truncated": truncated,
    }


def _surface_size(paths: list[Path]) -> dict[str, object]:
    existing = []
    for path in paths:
        if path.is_file() and not path.is_symlink():
            existing.append(path)
        elif path.is_dir() and not path.is_symlink():
            existing.extend(
                candidate
                for candidate in path.rglob("*")
                if candidate.is_file() and not candidate.is_symlink()
            )
    characters = sum(_count_text(path)[1] for path in existing)
    return {
        "detected_files": len(existing),
        "characters": characters,
        "estimated_tokens": estimate_token_range(characters),
        "status": "detected_on_disk_not_client_acceptance",
    }


def measure_instruction_surfaces(
    repo: str | os.PathLike[str],
) -> dict[str, object]:
    root = Path(repo).resolve()
    return {
        "antigravity": _surface_size(
            [root / "AGENTS.md", root / "GEMINI.md", root / ".agents" / "rules"]
        ),
        "claude": _surface_size([root / "CLAUDE.md", root / ".claude" / "rules"]),
        "codex": _surface_size([root / "AGENTS.md", root / "AGENTS.override.md"]),
    }


def estimate_repository_context(
    repo: str | os.PathLike[str],
    context_percent: int = EVIDENCE_PACKET_DEFAULT_PERCENT,
) -> dict[str, object]:
    root = Path(repo).resolve()
    if not root.is_dir():
        raise ValueError("repository must be an existing directory")
    corpus = measure_indexable_corpus(root)
    budget = context_budget(context_percent)
    corpus_tokens = corpus["estimated_tokens"]
    packet_tokens = budget["estimated_tokens"]
    upper_delta = max(0, corpus_tokens["upper"] - packet_tokens["lower"])
    return {
        "schema": 1,
        "aggregate_only": True,
        "repo": str(root),
        "indexable_corpus": corpus,
        "instruction_surfaces": measure_instruction_surfaces(root),
        "evidence_packet_budget": budget,
        "potential_context_delta": {
            "lower": 0,
            "upper": upper_delta,
            "unit": "estimated_tokens_per_retrieval",
            "condition": (
                "upper bound applies only against a hypothetical whole eligible "
                "corpus prompt; actual client baseline may already be selective"
            ),
        },
        "unobservable": [
            "provider system and developer prompts",
            "conversation history and automatic compaction",
            "provider tokenizer and cache hits",
            "client-selected files outside AnisGuard retrieval",
            "provider billing",
        ],
    }
