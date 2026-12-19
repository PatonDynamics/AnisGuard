#!/usr/bin/env python3
"""Create a privacy-reviewed, no-history developer-source candidate tree.

This is a local source export only. It never publishes, stages, commits, or
changes the source checkout. A reviewed redaction map is external input so
personal marker values never need to appear in this implementation.
"""

from __future__ import annotations

import argparse
import ctypes
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PRIVATE_RECORDS = {
    "docs/archive/ANISGUARD_BEHAVIOR_CONTEXT_AUDIT_2026-10-10.md",
    "docs/archive/ANISGUARD_CODEBASE_AUDIT_2026-10-09.md",
    "docs/archive/ANISGUARD_FINISH_AUDIT_2026-09-17.md",
    "docs/archive/ANISGUARD_FINISH_SPRINT_ORIENTATION_2026-09-16.md",
    "docs/ANISGUARD_LIAISON_BROTHERHOOD_HANDOFF_2026-10-09.md",
    "docs/archive/ANISGUARD_NEXT_SESSION_HANDOFF_2026-08-15.md",
    "docs/archive/CODEX_SYSTEM_AI_AUDIT_NEXT_CHAT_PROMPT_2026-09-12.md",
    "docs/archive/CODEX_SYSTEM_AI_AUDIT_RESULTS_2026-09-12.md",
    "docs/archive/PERSONAL_INSTRUCTION_INVENTORY.md",
    "docs/archive/PRODUCT_RECOVERY_LEDGER_2026-08-01.md",
    "docs/archive/ANISGUARD_SOVEREIGN_RESTORATION_LEDGER_2026-08-15.md",
    "docs/ANISGUARD_SUPER_SAIYAN_ROADMAP_2026-11-23.md",
    "docs/ANISGUARD_SYSTEM_AND_FLEET_MAP.md",
    "docs/NEXT_CONVERSATION_HANDOFF.md",
    "docs/OWNER_GO_LIVE_CHECKLIST.md",
    "docs/REPO_CLEANUP_SECURITY_COMPLIANCE_AUDIT_2026-11-22.md",
    "docs/SHAME.md",
    "docs/SUPER_PLEB_BACKEND_PORT_CATALOGUE_2026-08-16.md",
    "docs/SUPER_PLEB_INTERNAL_MEMORY_NEXT_CHAT_PROMPT_2026-08-16.md",
    "docs/USB_VERSION_COMPARISON_2026-11-22.md",
    "docs/progress/evidence/controller-host-switch.json",
    "docs/research/ANISGUARD_CONTINUITY_RESEARCH_2026-10-10.md",
    "docs/research/ANISGUARD_ENTERPRISE_LEARNING_PLAN_2026-10-25.md",
    "docs/research/ANISGUARD_RETRIEVAL_ARCHITECTURE_REVIEW_2026-10-18.md",
    "docs/research/BEHAVIOR_CONTEXT_AUDIT_2026-10-10.evidence.json",
    "docs/research/anisguard-module-research-2026-10-02.json",
    "docs/research/evidence/continuity-2026-10-10-openclaw-analysis-complete.json",
    "docs/research/evidence/continuity-2026-10-10-openclaw-analysis-initial.json",
    "docs/research/evidence/continuity-2026-10-10-super-pleb-memory.json",
    "docs/research/reference-source-20261010/README.md",
    "evaluation/compaction_continuity_observation_2026-09-07.md",
    "docs/progress/README.md",
    "docs/progress/snapshots/2026-10-18.json",
    "docs/progress/snapshots/2026-10-21.json",
    "docs/ANISGUARD_ADAPTIVE_MEMORY_AND_RUNTIME_PLAN_2026-09-11.md",
    "docs/ANISGUARD_CATALOGUE_CONTINUITY_PLAN_2026-10-09.md",
    "docs/ANISGUARD_CONTROLLER_HOST_ROUTE.md",
    "docs/ANISGUARD_CONTROLLER_IMPLEMENTATION_MATRIX.md",
    "docs/ANISGUARD_DELIVERY_BRIEF_2026-09-11.md",
    "docs/ANISGUARD_EXECUTIVE_DOSSIER.md",
    "docs/ANISGUARD_EXPERIMENTAL_CONTEXT_CONTROLLER.md",
    "docs/ANISGUARD_REPOSITORY_CLASSIFICATION_2026-10-30.md",
    "docs/ANISGUARD_SYSTEM_BOOK_AND_AUDIT.md",
    "docs/ANISGUARD_T507_RESTORATION_DESIGNS.md",
    "docs/ANISGUARD_WHOLE_BUILD_MAP.md",
    "docs/CODEX_SAVE_REVIEW_COMPACT_2026-10-12.md",
    "docs/FUTURE_MOBILE_AND_CONSUMER_ROADMAP.md",
    "docs/LIAISON_EVALUATION_NOTES.md",
    "docs/LIAISON_SUPER_PLEB_ADAPTER.md",
    "docs/LIAISON_SUPER_PLEB_PEER_PLAN.md",
    "docs/MODULE_MAP.md",
    "docs/OWNER_DESIGN_PREFERENCES.md",
    "docs/OWNER_DEVELOPMENT_PREFERENCES.md",
    "docs/RELEASE_READINESS.md",
    "docs/SELF_HOSTING_DISCUSSION_GUIDE.md",
    "docs/archive/ANISGUARD_DIRTY_WORKTREE_INVENTORY_2026-08-27.md",
    "docs/archive/ANISGUARD_EXECUTION_ORDER_2026-10-10.md",
    "docs/archive/ANISGUARD_MODULE_CLASSIFICATION_2026-10-26.md",
    "docs/archive/ANISGUARD_MULTI_DAY_EXECUTION_PLAN_2026-08-01.md",
    "docs/archive/ANISGUARD_ORIGINAL_DESIGN_CHRONOLOGY.md",
    "docs/archive/ANISGUARD_RECOVERY_ACCOUNTING.md",
    "docs/archive/ANISGUARD_SYSTEM_CONTEXT_2026-10-18.md",
    "docs/archive/ANISGUARD_WEEK_ONE_RECOVERY_PLAN_2026-08-27.md",
    "docs/archive/ELITE_AGENT_BASELINE_DRAFT.md",
    "docs/archive/FEATURE_READINESS_CENSUS_2026-07-28.md",
    "docs/archive/SOURCE_OF_TRUTH_MIGRATION_2026-07-28.md",
    "docs/archive/THREE_WEEK_PRODUCT_AUDIT_2026-08-01.md",
    "docs/research/ANISGUARD_CONTEXT_MODE_HINDSIGHT_REVIEW_2026-10-09.md",
    "docs/research/ANISGUARD_FREELLMAPI_REVIEW_2026-10-09.md",
    "docs/research/ANISGUARD_GRAND_LIBRARY_REVIEW_2026-10-22.md",
    "docs/research/ANISGUARD_HYBRID_CONTEXT_REVIEW_2026-10-19.md",
    "docs/research/ANISGUARD_NATIVE_PERFORMANCE_AND_FLOW_REVIEW_2026-10-18.md",
    "docs/research/ANISGUARD_OBSIDIAN_MIND_REVIEW_2026-10-12.md",
    "docs/research/ANISGUARD_PEER_DECISIONS_2026-10-12.md",
    "docs/research/ANISGUARD_TOP70_FRONTIER_BENCHMARK_2026-11-22.md",
    "docs/research/LIAISON_APPROVAL_RETRIEVAL_REVIEW_2026-10-18.md",
    "docs/research/SOURCE_LENS_DECOMPILER_REVIEW_2026-11-11.md",
    "docs/research/anisguard-retrieval-landscape-2026-11-04.json",
}
DERIVED_DOCUMENTS = {
    "AGENTS.md",
    "docs/ANISGUARD_COMPACTION_GUARD.md",
    "docs/ANISGUARD_MASTER_TODO.md",
    "docs/REPOSITORY_GUIDE.md",
    "docs/research/anisguard-hybrid-research-2026-10-06.json",
    "tools/source-lens/LOCAL_PORT_PROVENANCE.json",
}
POLICY_FIXTURES = {
    "scripts/check_public_artifacts.py",
    "scripts/package_release.py",
    "tests/frontend/bubble_map.spec.js",
    "tests/frontend/onboarding.spec.js",
    "tests/frontend/project-flow.spec.js",
    "tests/test_behavior_pack.py",
    "tests/test_conversation_insights.py",
    "tests/test_developer_profile.py",
    "tests/test_package_release.py",
}
PUBLIC_AGENT_FILES = {
    ".agents/skills/clear-context/SKILL.md",
    ".agents/skills/clear-context/references/finite-context.md",
    ".agents/skills/clear-context/references/save-before-compaction.md",
    ".agents/skills/clear-context/references/UPSTREAM_LICENSE.txt",
    ".agents/skills/clear-context/agents/openai.yaml",
}
BINARY_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".woff",
    ".woff2",
    ".ttf",
    ".ico",
    ".pdf",
}
GENERATED_VIEW_PATHS = (
    "docs/ANISGUARD_CAPABILITIES.md",
    "docs/ANISGUARD_MASTER_TODO.md",
    "docs/ANISGUARD_DOCUMENT_REGISTER.md",
    "workflow_contract.json",
    "agent_launch_contract.json",
    "working_set_contract.json",
    "global_context_contract.json",
    "memory_lifecycle_contract.json",
    "client_capability_contract.json",
    "anisguard_contract.py",
    "anisguard_contract.hpp",
)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def contains_forbidden_marker(data: bytes, markers: list[str]) -> bool:
    try:
        text = data.decode("utf-8").casefold()
        return any(marker.casefold() in text for marker in markers)
    except UnicodeDecodeError:
        lowered = data.lower()
        return any(marker.encode("utf-8").lower() in lowered for marker in markers)


def safe_relative(value: str) -> str:
    path = PurePosixPath(value)
    if (
        not value
        or "\\" in value
        or path.is_absolute()
        or any(p in {"", ".", ".."} for p in value.split("/"))
    ):
        raise ValueError(f"unsafe repository path: {value!r}")
    return path.as_posix()


def is_included(path: str) -> tuple[bool, str | None]:
    if path.startswith((".git/", ".codex/", ".vscode/")):
        return False, "private configuration, recovery, or Git history"
    if path.startswith(".agents/"):
        curated = path in PUBLIC_AGENT_FILES
        contributor_source = (
            path.startswith((".agents/skills/", ".agents/agents/"))
            and "/memory/" not in path
            and "/working/" not in path
            and "/library/" not in path
        )
        return (
            curated or contributor_source,
            None if curated or contributor_source else "private agent state",
        )
    if path in {"capability_ledger.json", ".codex/config.toml", ".vscode/mcp.json"}:
        return (
            path == "capability_ledger.json",
            None
            if path == "capability_ledger.json"
            else "live local client configuration",
        )
    if path in PRIVATE_RECORDS:
        return False, "private audit, handoff, diary, or observation record"
    return True, None


def redact_bytes(
    data: bytes, substitutions: list[dict[str, str]]
) -> tuple[bytes, list[dict[str, Any]]]:
    if not substitutions:
        return data, []
    replacements = {row["from"]: row["to"] for row in substitutions}
    counts = {source: 0 for source in replacements}
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        byte_replacements = {
            key.encode("utf-8"): value.encode("utf-8")
            for key, value in replacements.items()
        }
        byte_pattern = re.compile(
            b"|".join(
                re.escape(key)
                for key in sorted(byte_replacements, key=len, reverse=True)
            )
        )

        def replace_bytes(match: re.Match[bytes]) -> bytes:
            source = match.group(0).decode("utf-8")
            counts[source] += 1
            return byte_replacements[match.group(0)]

        data = byte_pattern.sub(replace_bytes, data)
        applied = [
            {
                "occurrences": count,
                "replacement_sha256": sha(replacements[source].encode("utf-8")),
            }
            for source, count in counts.items()
            if count
        ]
        return data, applied
    pattern = re.compile(
        "|".join(re.escape(key) for key in sorted(replacements, key=len, reverse=True))
    )

    def replace(match: re.Match[str]) -> str:
        source = match.group(0)
        counts[source] += 1
        return replacements[source]

    text = pattern.sub(replace, text)
    applied = [
        {
            "occurrences": count,
            "replacement_sha256": sha(replacements[source].encode("utf-8")),
        }
        for source, count in counts.items()
        if count
    ]
    return text.encode("utf-8"), applied


def preserve_legacy_exclusions(
    original: bytes, derived: bytes, substitutions: list[dict[str, str]]
) -> tuple[bytes, list[dict[str, Any]]]:
    """Keep renamed instruction-file exclusions without publishing their labels."""
    text = original.decode("utf-8")
    match = re.search(
        "static const std::set<std::string> excludedFiles = \\{(?P<body>[\\s"
        "\\S]*?)\\n    \\};",
        text,
    )
    if match is None:
        raise ValueError("native exclusion set shape changed; review source projection")
    fingerprints = []
    for line in match["body"].splitlines():
        if not line.strip():
            continue
        literal = re.fullmatch(r'\s*"([^"\\]+)"\s*,?\s*', line)
        if literal is None:
            raise ValueError("native exclusion entry requires source projection review")
        old = literal[1]
        renamed, _ = redact_bytes(old.encode("utf-8"), substitutions)
        if renamed != old.encode("utf-8"):
            fingerprints.append(sha(old.lower().encode("utf-8")))
    if not fingerprints:
        return derived, []
    anchor = (
        b"    if (excludedFiles.count(lowerFilename) > 0) {\n"
        b"        return true;\n    }\n"
    )
    if derived.count(anchor) != 1:
        raise ValueError("native exclusion consumer changed; review source projection")
    guards = " ||\n        ".join(
        'sha256Hex(lowerFilename) == "' + value + '"'
        for value in sorted(set(fingerprints))
    )
    compatibility = (
        "    // Preserve old instruction-file exclusions after portable examp"
        "le renaming.\n"
        "    if (" + guards + ") return true;\n"
    ).encode("utf-8")
    return derived.replace(anchor, anchor + compatibility, 1), [
        {
            "kind": "preserved_legacy_exclusion_fingerprints",
            "rules": len(set(fingerprints)),
        }
    ]


def normalize_machine_paths(data: bytes) -> tuple[bytes, list[dict[str, Any]]]:
    """Normalize absolute machine paths in the reviewed derived-document set only."""
    text = data.decode("utf-8")
    counts: dict[str, int] = {}
    patterns = (
        (r"(?P<uri>file://)?/path/to/your/home/workspace-shield(?=/|\b)", "checkout"),
        (
            r"(?P<uri>file://)?(?<!/path/to/your)/(?:home|Users)/[A-Za-z0-9][A-Za-z0-9._-]*/workspace-shield(?=/|\b)",
            "checkout",
        ),
        (
            r"(?P<uri>file://)?(?<!/path/to/your)/(?:home|Users)/[A-Za-z0-9][A-Za-z0-9._-]*",
            "home",
        ),
        (
            r"(?i)(?P<uri>file:///)?[A-Z]:\\Users\\[A-Za-z0-9][A-Za-z0-9._-]*\\workspace-shield(?=\\|\b)",
            "checkout",
        ),
        (
            r"(?i)(?P<uri>file:///)?[A-Z]:\\Users\\[A-Za-z0-9][A-Za-z0-9._-]*",
            "home",
        ),
    )
    for pattern, category in patterns:

        def replace(match: re.Match[str], category: str = category) -> str:
            counts[category] = counts.get(category, 0) + 1
            prefix = match.groupdict().get("uri") or ""
            replacement = (
                "/path/to/your/checkout"
                if category == "checkout"
                else "/path/to/your/home"
            )
            if prefix.lower().startswith("file:"):
                replacement = "file://" + replacement
            return replacement

        text = re.sub(pattern, replace, text)
    return text.encode("utf-8"), [
        {
            "kind": "machine_absolute_path_normalization",
            "category": key,
            "occurrences": count,
        }
        for key, count in sorted(counts.items())
    ]


def project_instructions(path: str, data: bytes) -> tuple[bytes, list[dict[str, Any]]]:
    if path != "AGENTS.md":
        return data, []
    text = data.decode("utf-8")
    legacy_pattern = re.compile(
        "- This worktree may contain unrelated user changes\\..*?\\n- Start f"
        "rom the affected entry point",
        re.DOTALL,
    )
    legacy_replacement = (
        "- Preserve unrelated changes and use preview, drift refusal, receipts, and "
        "reversal for consequential local edits.\n"
        "- This developer-source profile omits the private owner programme an"
        "d acceptance "
        "records. It grants no standing owner authorization; the current oper"
        "ator request "
        "and repository authority chain determine permitted work.\n"
        "- Start from the affected entry point"
    )
    text, count = legacy_pattern.subn(legacy_replacement, text)
    if count != 1:
        modern_pattern = re.compile(
            r"^- \*\*(?:Current owner authorization \([^)]+\)|Owner authority & remote actions):\*\*.*$",
            re.MULTILINE,
        )
        modern_replacement = (
            "- **Developer-source authority:** This developer-source profile omits "
            "the private owner programme and acceptance records. It grants no "
            "standing owner authorization; the current operator request and "
            "repository authority chain determine permitted work."
        )
        text, count = modern_pattern.subn(modern_replacement, text)
    if count != 1:
        raise ValueError("AGENTS.md source projection anchor drift")
    return text.encode("utf-8"), [
        {"kind": "private_owner_authorization_projection", "occurrences": 1}
    ]


def project_book_status(
    path: str, data: bytes, source_commit: str
) -> tuple[bytes, list[dict[str, Any]]]:
    if path != "docs/ANISGUARD_SYSTEM_BOOK_AND_AUDIT.md":
        return data, []
    text = data.decode("utf-8")
    pattern = re.compile(
        "## 1\\. Current position and evidence\\n.*?(?=## 2\\. Architecture a"
        "nd what remains to prove)",
        re.DOTALL,
    )
    replacement = (
        "## 1. Current position and evidence\n\n"
        "This developer-source candidate intentionally omits private owner programme, "
        "progress and closure records, diaries, and owner acceptance evidence"
        ". No accepted "
        "outcome count, completed-task count, or owner-completion score is as"
        "serted here. "
        "The retained task register is descriptive engineering input and does"
        " not replace "
        "the missing owner evidence.\n\n"
        f"Source commit: `{source_commit}`. "
        "This local candidate is not a publication or "
        "licence clearance.\n\n"
    )
    projected, count = pattern.subn(replacement, text, count=1)
    if count != 1:
        raise ValueError("system-book current-position projection anchor drift")
    return projected.encode("utf-8"), [
        {"kind": "private_programme_status_projection", "occurrences": 1}
    ]


def derive_ledger(data: bytes, source_commit: str) -> bytes:
    ledger = json.loads(data)
    ledger.pop("completion_programme", None)
    ledger.pop("owner_acceptance", None)
    for task in ledger.get("tasks", []):
        for key in (
            "closure_receipt",
            "closure_source_revision",
            "notes",
            "private_note",
            "owner_acceptance",
            "evidence",
        ):
            task.pop(key, None)
    for capability in ledger.get("capabilities", []):
        for key in ("evidence", "notes", "private_note", "owner_acceptance"):
            capability.pop(key, None)
    for document in ledger.get("documents", []):
        for key in ("evidence", "notes", "private_note", "owner_acceptance"):
            document.pop(key, None)
    ledger["documents"] = [
        doc
        for doc in ledger.get("documents", [])
        if doc.get("path") not in PRIVATE_RECORDS
        and not doc.get("path", "").startswith(
            (".codex/", ".vscode/", ".agents/memory/", "docs/progress/")
        )
    ]
    authority = ledger.get("authority")
    if isinstance(authority, dict) and isinstance(
        authority.get("historical_evidence"), list
    ):
        authority["historical_evidence"] = [
            path
            for path in authority["historical_evidence"]
            if path not in PRIVATE_RECORDS
        ]
    ledger["canonical_build"]["repository"] = "."
    ledger["source_export"] = {
        "schema_version": 1,
        "kind": "developer_source",
        "owner_programme": "omitted_private",
        "acceptance_evidence": "not_distributed",
        "source_commit": source_commit,
    }
    return (json.dumps(ledger, indent=2, ensure_ascii=False) + "\n").encode()


def git_paths(root: Path) -> tuple[str, list[str]]:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        check=True,
        text=True,
        capture_output=True,
    ).stdout.strip()
    raw = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True
    ).stdout
    return commit, sorted(
        safe_relative(p.decode("utf-8")) for p in raw.split(b"\0") if p
    )


def read_regular_nofollow(
    root: Path, relative: str
) -> tuple[bytes, dict[str, int], int]:
    """Open each path component without following symlinks and read one regular file."""
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    directory = getattr(os, "O_DIRECTORY", 0)
    root_fd = os.open(root, os.O_RDONLY | directory)
    parent_fd = root_fd
    opened: list[int] = []
    try:
        parts = PurePosixPath(relative).parts
        for part in parts[:-1]:
            next_fd = os.open(
                part, os.O_RDONLY | directory | nofollow, dir_fd=parent_fd
            )
            opened.append(next_fd)
            parent_fd = next_fd
        fd = os.open(
            parts[-1], os.O_RDONLY | nofollow | os.O_NONBLOCK, dir_fd=parent_fd
        )
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f"source is not a regular file: {relative}")
            chunks = []
            while True:
                chunk = os.read(fd, 1024 * 1024)
                if not chunk:
                    break
                chunks.append(chunk)
            identity = {
                "device": info.st_dev,
                "inode": info.st_ino,
                "size": info.st_size,
                "mtime_ns": info.st_mtime_ns,
                "ctime_ns": info.st_ctime_ns,
                "mode": info.st_mode & 0o777,
            }
            return b"".join(chunks), identity, info.st_mode & 0o111
        finally:
            os.close(fd)
    finally:
        for fd in reversed(opened):
            os.close(fd)
        os.close(root_fd)


def refresh_output_hashes(root: Path, files: list[dict[str, Any]]) -> None:
    """Rebind copied-source rows to the final generated output bytes and modes."""
    for row in files:
        path = root / safe_relative(row["path"])
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"candidate output is not a regular file: {row['path']}")
        data = path.read_bytes()
        mode = path.stat().st_mode
        row["output_sha256"] = sha(data)
        row["bytes"] = len(data)
        row["mode"] = "100755" if mode & 0o111 else "100644"


def rename_new_directory(source: Path, destination: Path) -> None:
    """Publish a complete directory without ever replacing an existing path."""
    if sys.platform.startswith("linux"):
        libc = ctypes.CDLL(None, use_errno=True)
        renameat2 = getattr(libc, "renameat2", None)
        if renameat2 is not None:
            renameat2.argtypes = [
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_uint,
            ]
            renameat2.restype = ctypes.c_int
            result = renameat2(
                -100, os.fsencode(source), -100, os.fsencode(destination), 1
            )
            if result == 0:
                return
            error = ctypes.get_errno()
            if error == errno.EEXIST:
                raise FileExistsError(
                    f"refusing to replace existing output: {destination}"
                )
            raise OSError(error, os.strerror(error), str(destination))
    # Without an atomic no-replace directory primitive, fail closed. A
    # per-file fallback can overwrite content added after destination
    # reservation, while recursive rollback can delete that content.
    raise OSError(
        errno.ENOTSUP,
        "atomic no-replace directory publication is unavailable",
        str(destination),
    )


def _resolve_included_paths(
    root: Path, include_paths: list[str]
) -> tuple[str, list[str]]:
    commit, tracked = git_paths(root)
    extra = [safe_relative(p) for p in include_paths]
    if len(extra) != len(set(extra)):
        raise ValueError("--include-path entries must be unique")
    for path in extra:
        if path in tracked:
            raise ValueError(f"--include-path is only for untracked files: {path}")
        resolved = (root / path).resolve(strict=True)
        if (
            root not in resolved.parents
            or not resolved.is_file()
            or (root / path).is_symlink()
        ):
            raise ValueError(
                f"included file must be a regular in-repository file: {path}"
            )
    return commit, sorted(set(tracked) | set(extra))


def _validate_redaction_entries(substitutions: list[Any], forbidden: list[Any]) -> None:
    for row in substitutions:
        if (
            not isinstance(row, dict)
            or set(row) != {"from", "to"}
            or not isinstance(row["from"], str)
            or not row["from"]
            or not isinstance(row["to"], str)
            or not row["to"]
        ):
            raise ValueError("redaction map entries are invalid")
    if any(not isinstance(v, str) or not v for v in forbidden):
        raise ValueError("redaction map entries are invalid")


def _load_redaction_map(
    redaction_map: Path,
) -> tuple[Path, str, bytes, dict[str, int], str, list[dict[str, str]], list[str]]:
    redaction_map = redaction_map.expanduser().absolute()
    if redaction_map.is_symlink() or not redaction_map.is_file():
        raise ValueError("redaction map must be a regular file, not a symlink")
    redaction_root = redaction_map.parent.resolve(strict=True)
    redaction_relative = safe_relative(redaction_map.name)
    redaction_bytes, redaction_identity, _ = read_regular_nofollow(
        redaction_root, redaction_relative
    )
    redaction_map_sha256 = sha(redaction_bytes)
    redactions = json.loads(redaction_bytes.decode("utf-8"))
    required_keys = {"schema_version", "substitutions", "forbidden_markers"}
    if (
        not required_keys <= redactions.keys()
        or redactions.get("schema_version") != 1
        or not isinstance(redactions.get("substitutions"), list)
        or not isinstance(redactions.get("forbidden_markers"), list)
    ):
        raise ValueError("redaction map schema is invalid")
    substitutions = redactions["substitutions"]
    forbidden = redactions["forbidden_markers"]
    _validate_redaction_entries(substitutions, forbidden)
    substitutions = sorted(
        substitutions, key=lambda row: len(row["from"]), reverse=True
    )
    return (
        redaction_root,
        redaction_relative,
        redaction_bytes,
        redaction_identity,
        redaction_map_sha256,
        substitutions,
        forbidden,
    )


def _plan_export_files(
    current: list[str], substitutions: list[dict[str, str]]
) -> tuple[list[tuple[str, str]], list[dict[str, str]]]:
    planned: list[tuple[str, str]] = []
    omissions: list[dict[str, str]] = []
    output_sources: dict[str, str] = {}
    generated_views = set(GENERATED_VIEW_PATHS)
    exporter_generated = {
        "SOURCE_EXPORT_NOTES.md",
        "examples/client-config/codex-config.toml.template",
    }
    for relative in current:
        include, reason = is_included(relative)
        if not include:
            omissions.append(
                {
                    "path_sha256": sha(relative.encode("utf-8")),
                    "reason": reason or "not in reviewed source profile",
                }
            )
            continue
        exported_relative = relative
        for row in substitutions:
            exported_relative = exported_relative.replace(row["from"], row["to"])
        exported_relative = safe_relative(exported_relative)
        if output_sources.get(exported_relative) is not None:
            raise ValueError("redacted output path collision; refusing candidate")
        if exported_relative in exporter_generated or (
            exported_relative in generated_views and exported_relative != relative
        ):
            raise ValueError("redacted output collides with a generated candidate file")
        output_sources[exported_relative] = relative
        planned.append((relative, exported_relative))
    return planned, omissions


def _transform_derived_document(
    relative: str, data: bytes, commit: str
) -> tuple[bytes, list[dict[str, Any]]]:
    transforms: list[dict[str, Any]] = []
    data, instruction_projection = project_instructions(relative, data)
    if instruction_projection:
        transforms.append({"path": relative, "operations": instruction_projection})
    data, book_projection = project_book_status(relative, data, commit)
    if book_projection:
        transforms.append({"path": relative, "operations": book_projection})
    data, path_transforms = normalize_machine_paths(data)
    if path_transforms:
        transforms.append({"path": relative, "operations": path_transforms})
    if re.search(
        rb"(?i)(?<!/path/to/your)(?:/home/[^/\s]+|/Users/[^/\s]+|[A-Z]:\\Users\\[^\\\s]+)",
        data,
    ):
        raise ValueError(
            f"unreviewed machine-specific path remains in derived document: {relative}"
        )
    return data, transforms


PROSE_PATH_NORMALIZATION_EXTENSIONS = {".md", ".txt", ".json", ".rst"}


def _normalize_non_derived_paths(
    relative: str, data: bytes
) -> tuple[bytes, list[dict[str, Any]]]:
    suffix = Path(relative).suffix.lower()
    if (
        relative in POLICY_FIXTURES
        or suffix in BINARY_EXTENSIONS
        or suffix not in PROSE_PATH_NORMALIZATION_EXTENSIONS
    ):
        return data, []
    try:
        return normalize_machine_paths(data)
    except UnicodeDecodeError:
        return data, []


def _transform_file_data(
    relative: str,
    data: bytes,
    substitutions: list[dict[str, str]],
    forbidden: list[str],
    commit: str,
) -> tuple[bytes, list[dict[str, Any]]]:
    transforms: list[dict[str, Any]] = []
    if Path(relative).suffix.lower() not in BINARY_EXTENSIONS:
        original_data = data
        data, applied = redact_bytes(data, substitutions)
        if applied:
            transforms.append({"path": relative, "replacements": applied})
        if relative == "gem-core.cpp":
            data, compatibility = preserve_legacy_exclusions(
                original_data, data, substitutions
            )
            if compatibility:
                transforms.append({"path": relative, "operations": compatibility})
    if relative == "capability_ledger.json":
        data = derive_ledger(data, commit)
        transforms.append(
            {"path": relative, "kind": "strict_source_profile_projection"}
        )
    if relative in DERIVED_DOCUMENTS:
        data, doc_transforms = _transform_derived_document(relative, data, commit)
        transforms.extend(doc_transforms)
    else:
        data, path_transforms = _normalize_non_derived_paths(relative, data)
        transforms.extend(path_transforms)
    if contains_forbidden_marker(data, forbidden):
        raise ValueError(
            f"reviewed personal marker remains after transformation: {relative}"
        )
    return data, transforms


def _write_candidate_scaffold(temporary: Path) -> None:
    run = subprocess.run(
        [sys.executable, "scripts/generate_capability_docs.py"],
        cwd=temporary,
        text=True,
        capture_output=True,
    )
    if run.returncode:
        raise RuntimeError(
            "source-profile generator failed: "
            f"{run.stderr.strip() or run.stdout.strip()}"
        )
    for cache in temporary.rglob("__pycache__"):
        shutil.rmtree(cache)
    for bytecode in temporary.rglob("*.pyc"):
        bytecode.unlink()
    notes = temporary / "SOURCE_EXPORT_NOTES.md"
    notes.write_text(
        "# Developer source candidate\n\n"
        "This tree contains application source, developer tests, CI and b"
        "uild inputs. "
        "It has no Git history and omits private local configuration, rec"
        "overy records, "
        "diaries, closure receipts and owner acceptance evidence. The gen"
        "erated Work Plan "
        "reports that owner programme as unavailable.\n\n"
        "This is a local review candidate. It is not a publication, licen"
        "ce, privacy, "
        "credential or owner-acceptance clearance. Rebuild generated view"
        "s from the "
        "projected capability ledger before making source changes. The Wo"
        "rk Plan lists "
        "the engineering task register but omits owner completion counts "
        "and the active "
        "private programme because that evidence is unavailable here.\n\n"
        "## Developer checks\n\n"
        "Run `python3 scripts/generate_capability_docs.py --check`, "
        "`mkdir -p release-bundle/source-build` then "
        "`ANISGUARD_NATIVE_ARTIFACT_PATH=release-bundle/source-build/gem-"
        "core bash scripts/ci.sh native` "
        "(builds the native runtime at `release-bundle/source-build/gem-c"
        "ore` and runs the core tests), "
        "and `python3 -m pytest -q`. Frontend checks use `npm ci`, `npm run lint`, "
        "`npm test`, and `npm run test:ui`. Node.js and the Playwright br"
        "owser runtime "
        "are required for the frontend checks. The source tree intentiona"
        "lly has no "
        "Git history; Git-diff CI checks require a disposable initialized"
        " checkout.\n\n"
        "## Client configuration template\n\n"
        "See `examples/client-config/codex-config.toml.template`. Replace"
        " its explicit "
        "placeholder with your own checkout path and set `ANISGUARD_REPO_"
        "ROOT` to that "
        "same repository. Do not reuse a working configuration from anoth"
        "er machine.\n",
        encoding="utf-8",
    )
    template = temporary / "examples/client-config/codex-config.toml.template"
    template.parent.mkdir(parents=True, exist_ok=True)
    template.write_text(
        "# Example only. Replace each placeholder with your own checkout/"
        "runtime/index.\n"
        "[mcp_servers.anisguard]\n"
        'command = "/ABSOLUTE/PATH/TO/YOUR/WORKSPACE-SHIELD/release-bundl'
        'e/source-build/gem-core"\n'
        'args = ["mcp"]\n'
        'env = { ANISGUARD_REPO_ROOT = "/ABSOLUTE/PATH/TO/YOUR/WORKSPACE-SHIELD", '
        'ANISGUARD_RUNTIME_ROOT = "/ABSOLUTE/PATH/TO/YOUR/WORKSPACE-SHIELD", '
        'GEM_CORE_INDEX_PATH = "/ABSOLUTE/PATH/TO/YOUR/WORKSPACE-SHIELD/.'
        'agents/anisguard-index.bin" }\n',
        encoding="utf-8",
    )


def _scrub_metadata(value: Any, substitutions: list[dict[str, str]]) -> Any:
    if isinstance(value, str):
        for row in substitutions:
            value = value.replace(row["from"], row["to"])
        return value
    if isinstance(value, list):
        return [_scrub_metadata(item, substitutions) for item in value]
    if isinstance(value, dict):
        return {
            key: _scrub_metadata(item, substitutions) for key, item in value.items()
        }
    return value


def _build_manifest(
    temporary: Path,
    commit: str,
    redaction_map_sha256: str,
    files: list[dict[str, Any]],
    omissions: list[dict[str, str]],
    transforms: list[dict[str, Any]],
    substitutions: list[dict[str, str]],
    forbidden: list[str],
) -> dict[str, Any]:
    generated = []
    for relative in GENERATED_VIEW_PATHS:
        path = temporary / relative
        if path.is_file():
            data = path.read_bytes()
            generated.append(
                {"path": relative, "output_sha256": sha(data), "bytes": len(data)}
            )
    for relative in (
        "SOURCE_EXPORT_NOTES.md",
        "examples/client-config/codex-config.toml.template",
    ):
        data = (temporary / relative).read_bytes()
        generated.append(
            {"path": relative, "output_sha256": sha(data), "bytes": len(data)}
        )
    manifest = {
        "schema_version": 1,
        "kind": "developer_source_candidate",
        "source_commit": commit,
        "source_state": "tracked_worktree_overlay_plus_exact_untracked_includes",
        "redaction_map_sha256": redaction_map_sha256,
        "files": sorted(files, key=lambda row: row["path"]),
        "generated_views": generated,
        "omissions": sorted(omissions, key=lambda row: row["path_sha256"]),
        "transformations": transforms,
        "privacy_boundary": "local candidate only; no independent credential or c"
        "omprehensive PII clearance",
        "owner_programme": "omitted_private",
        "acceptance_evidence": "not_distributed",
        "build_prerequisites": [
            "Python dependencies in requirements-dev.txt",
            "C++17 compiler",
            "Node.js for frontend and Source Lens checks",
            "browser runtime for Playwright checks",
        ],
    }
    manifest = _scrub_metadata(manifest, substitutions)
    pathnames = [row["path"] for row in files] + [row["path"] for row in generated]
    if any(
        marker.casefold() in name.casefold()
        for marker in forbidden
        for name in pathnames
    ):
        raise ValueError("reviewed personal marker remains in exported pathnames")
    (temporary / "SOURCE_EXPORT_MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def _verify_candidate_tree(temporary: Path, forbidden: list[str]) -> None:
    for path in temporary.rglob("*"):
        if path.is_symlink():
            raise ValueError(
                "candidate unexpectedly contains a symlink: "
                f"{path.relative_to(temporary)}"
            )
        if path.is_file() and path.suffix.lower() not in BINARY_EXTENSIONS:
            if contains_forbidden_marker(path.read_bytes(), forbidden):
                raise ValueError(
                    "reviewed personal marker remains in candidate file: "
                    f"{path.relative_to(temporary)}"
                )
    if any(
        marker.casefold() in p.relative_to(temporary).as_posix().casefold()
        for marker in forbidden
        for p in temporary.rglob("*")
    ):
        raise ValueError("reviewed personal marker remains in candidate pathnames")


def _verify_sources_unchanged(
    root: Path,
    source_hashes: dict[str, tuple[str, dict[str, int]]],
    redaction_root: Path,
    redaction_relative: str,
    redaction_bytes: bytes,
    redaction_identity: dict[str, int],
) -> None:
    for relative, (expected_hash, expected_identity) in source_hashes.items():
        content, identity, _ = read_regular_nofollow(root, relative)
        if sha(content) != expected_hash or identity != expected_identity:
            raise ValueError(
                f"source changed during export; refusing candidate: {relative}"
            )
    current_map_bytes, current_map_identity, _ = read_regular_nofollow(
        redaction_root, redaction_relative
    )
    if (
        current_map_bytes != redaction_bytes
        or current_map_identity != redaction_identity
    ):
        raise ValueError("redaction map changed during export; refusing candidate")


def create_export(
    output: Path, redaction_map: Path, include_paths: list[str]
) -> dict[str, Any]:
    root = ROOT.resolve()
    output = output.expanduser().absolute()
    if output.exists():
        raise FileExistsError(f"refusing to replace existing output: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    commit, current = _resolve_included_paths(root, include_paths)
    (
        redaction_root,
        redaction_relative,
        redaction_bytes,
        redaction_identity,
        redaction_map_sha256,
        substitutions,
        forbidden,
    ) = _load_redaction_map(redaction_map)
    planned, omissions = _plan_export_files(current, substitutions)

    temporary = Path(tempfile.mkdtemp(prefix=f".{output.name}.", dir=output.parent))
    try:
        files: list[dict[str, Any]] = []
        source_hashes: dict[str, tuple[str, dict[str, int]]] = {}
        transforms: list[dict[str, Any]] = []
        for relative, exported_relative in planned:
            data, identity, executable_bits = read_regular_nofollow(root, relative)
            source_hash = sha(data)
            source_hashes[relative] = (source_hash, identity)
            data, file_transforms = _transform_file_data(
                relative, data, substitutions, forbidden, commit
            )
            transforms.extend(file_transforms)
            target = temporary / exported_relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            target.chmod(0o755 if executable_bits else 0o644)
            files.append(
                {
                    "path": exported_relative,
                    "source_sha256": source_hash,
                    "output_sha256": sha(data),
                    "bytes": len(data),
                    "mode": "100755" if executable_bits else "100644",
                }
            )

        _write_candidate_scaffold(temporary)
        refresh_output_hashes(temporary, files)
        manifest = _build_manifest(
            temporary,
            commit,
            redaction_map_sha256,
            files,
            omissions,
            transforms,
            substitutions,
            forbidden,
        )
        _verify_candidate_tree(temporary, forbidden)
        _verify_sources_unchanged(
            root,
            source_hashes,
            redaction_root,
            redaction_relative,
            redaction_bytes,
            redaction_identity,
        )
        rename_new_directory(temporary, output)
        return manifest
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="new candidate directory; existing paths are refused",
    )
    parser.add_argument(
        "--redactions",
        required=True,
        type=Path,
        help="external, source-hash-bound reviewed redaction map",
    )
    parser.add_argument(
        "--include-path",
        action="append",
        default=[],
        help="one exact untracked regular source file, may be repeated",
    )
    args = parser.parse_args()
    manifest = create_export(args.output, args.redactions, args.include_path)
    print(
        f"Created local source candidate: {args.output} "
        f"({len(manifest['files'])} copied source files)"
    )
    print(f"Manifest: {args.output / 'SOURCE_EXPORT_MANIFEST.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
