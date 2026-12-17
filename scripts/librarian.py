#!/usr/bin/env python3
"""
AnisGuard Librarian — Report-Only Memory Maintenance Scanner
============================================================

Responsibilities:
  1. EPISODIC CANDIDATES   — Estimate reviewed compaction savings without
                              rewriting episodes.
  2. DUPLICATE CANDIDATES  — Report >70% trigram-overlap archival candidates
                              without removing either record.
  3. SCOPE CANDIDATES      — Report untagged archival entries without inserting
                              tags.
  4. CAP REPORTING         — Report local tier sizes without truncation.

Run modes:
  python3 librarian.py --repo /path/to/repo     # Single-repo report
  python3 librarian.py --dry-run --repo ...     # Compatibility alias

Every mode is report-only. Reviewed durable transitions use
memory_lifecycle.py preview/apply/reverse. Scheduled reviewed maintenance is a
later task; a timer must never silently mutate memory.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path

# ── Hard caps (bytes) ─────────────────────────────────────────────────────────
CAP_EPISODIC = 15 * 1024  # 15KB  — episodic_memory.md
CAP_ARCHIVAL = 10 * 1024  # 10KB  — archival_memory.md
CAP_GLOBAL_CORE = 2 * 1024  # 2KB   — global_core.md
CAP_GLOBAL_ARCH = 12 * 1024  # 12KB  — global_archival.md (10 GLOBAL_HOOKs)

# ── Global memory paths ───────────────────────────────────────────────────────
GLOBAL_MEMORY_DIR = Path.home() / ".gemini" / "config" / "gem_memory"
GLOBAL_CORE_PATH = GLOBAL_MEMORY_DIR / "global_core.md"
GLOBAL_ARCH_PATH = GLOBAL_MEMORY_DIR / "global_archival.md"

# ── Episode header pattern ────────────────────────────────────────────────────
EPISODE_RE = re.compile(r"^### Episode \d+:", re.MULTILINE)

# ── Archival entry header pattern ─────────────────────────────────────────────
ENTRY_RE = re.compile(r"^### Entry \d+:", re.MULTILINE)

# ── GLOBAL_HOOK / REPO_HOOK tag patterns ─────────────────────────────────────
GLOBAL_HOOK_RE = re.compile(r"^# GLOBAL_HOOK\s*$", re.MULTILINE)
REPO_HOOK_RE = re.compile(r"^# REPO_HOOK\s*$", re.MULTILINE)

# Fixed ceilings apply to the structured report used by reviewed scheduler jobs.
REPORT_MAX_FILE_BYTES = 256 * 1024
REPORT_MAX_RECORDS = 128
REPORT_MAX_PAIRS = 2048
REPORT_MAX_SAMPLES = 20
REPORT_HEADING_RE = re.compile(r"(?m)^#{1,3}\s+[^#\r\n][^\r\n]*$")


def _report_read(path: Path) -> tuple[dict, str | None]:
    """Read one exact tier without following a link or consuming an oversized file."""
    try:
        before = path.lstat()
    except FileNotFoundError:
        return {"present": False, "state": "absent", "bytes": None}, None
    if not stat.S_ISREG(before.st_mode):
        raise ValueError("regular_file_required")
    if before.st_size > REPORT_MAX_FILE_BYTES:
        return {
            "present": True,
            "state": "size_limit",
            "bytes": before.st_size,
        }, None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as handle:
        opened = os.fstat(handle.fileno())
        if not stat.S_ISREG(opened.st_mode):
            raise ValueError("regular_file_required")
        raw = handle.read(REPORT_MAX_FILE_BYTES + 1)
        after = os.fstat(handle.fileno())
    current = path.lstat()
    signatures = {
        (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)
        for s in (before, opened, after, current)
    }
    if len(signatures) != 1 or len(raw) > REPORT_MAX_FILE_BYTES:
        raise ValueError("tier_changed_during_read")
    return {
        "present": True,
        "state": "read",
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }, raw.decode("utf-8")


def _report_records(content: str, tier: str) -> tuple[list[dict], int]:
    """Recognise existing forms; keep locators separate from record bodies."""
    headings = [
        match
        for match in REPORT_HEADING_RE.finditer(content)
        if not GLOBAL_HOOK_RE.fullmatch(match.group(0))
        and not REPO_HOOK_RE.fullmatch(match.group(0))
    ]
    records = []
    count = 0
    for index, match in enumerate(headings):
        heading = match.group(0)
        if tier == "episodic":
            recognized = re.match(r"^### Episode\s+", heading)
        else:
            recognized = re.match(
                r"^### (?:Entry\s+|Archived episode\s+|Lifecycle archive\s+)",
                heading,
                re.IGNORECASE,
            )
        if not recognized:
            continue
        count += 1
        if len(records) == REPORT_MAX_RECORDS:
            continue
        end = headings[index + 1].start() if index + 1 < len(headings) else len(content)
        body = content[match.end() : end]
        records.append(
            {
                "line": content.count("\n", 0, match.start()) + 1,
                "sha256": hashlib.sha256(
                    content[match.start() : end].encode()
                ).hexdigest(),
                "body": body,
                "legacy_entry": heading.startswith("### Entry "),
            }
        )
    return records, count


def _report_tier(memory_dir: Path, tier: str) -> tuple[dict, str | None, dict | None]:
    """Separate successful observations, absent tiers and redacted read failures."""
    failure = None
    try:
        health, content = _report_read(memory_dir / f"{tier}_memory.md")
    except (OSError, ValueError) as exc:
        health = {"state": "failed", "present": None, "bytes": None}
        # Fixed codes and exception types disclose no memory text or OS paths.
        reason = str(exc) if type(exc) is ValueError else type(exc).__name__
        failure = {"tier": tier, "reason": reason}
        content = None
    health["path"] = f".agents/memory/{tier}_memory.md"
    threshold = {"episodic": CAP_EPISODIC, "archival": CAP_ARCHIVAL}.get(tier)
    health.update(
        cap_bytes=None,
        over_cap=None,
        cap_observed=False,
        cap_policy="native_limit_not_observed_by_standalone_reporter",
        legacy_comparison=None
        if threshold is None
        else {
            "threshold_bytes": threshold,
            "above_threshold": health["bytes"] > threshold
            if health["bytes"] is not None
            else None,
            "provenance": "legacy_librarian_threshold",
            "canonical_limit": False,
            "size_candidate_generated": False,
        },
    )
    return health, content, failure


def _report_archival_candidates(records: list[dict], candidate) -> tuple[int, bool]:
    """Reuse legacy candidate heuristics under a fixed pair-comparison budget."""
    comparisons = 0
    limited = False
    kept = []
    for record in records:
        body = record["body"]
        if record["legacy_entry"] and not (
            GLOBAL_HOOK_RE.search(body) or REPO_HOOK_RE.search(body)
        ):
            candidate("scope_tag_review", "archival", record)
        if not body.strip():
            continue
        fingerprint = _trigrams(body)
        duplicate = None
        for previous, previous_fp in kept:
            if comparisons == REPORT_MAX_PAIRS:
                limited = True
                break
            comparisons += 1
            if _jaccard(fingerprint, previous_fp) > 0.70:
                duplicate = previous
                break
        if duplicate is not None:
            candidate(
                "duplicate_review",
                "archival",
                record,
                similar_to_line=duplicate["line"],
            )
        else:
            kept.append((record, fingerprint))
    return comparisons, limited


def _report_scope(repo_path: str) -> tuple[Path, Path]:
    """Resolve one repository while refusing linked memory directories."""
    repo = Path(repo_path).expanduser().resolve(strict=True)
    if not repo.is_dir():
        raise ValueError("repository_directory_required")
    memory_dir = repo / ".agents" / "memory"
    for directory in (repo / ".agents", memory_dir):
        if directory.is_symlink():
            raise ValueError("repository_memory_link_refused")
    return repo, memory_dir


def report_for_repo(repo_path: str) -> dict:
    """Bounded repository-only candidate preview without persistent writes."""
    repo, memory_dir = _report_scope(repo_path)
    failures = []
    tiers = {}
    samples = []
    counts = {"duplicate_review": 0, "scope_tag_review": 0}
    limited = False
    comparisons = 0

    def candidate(kind, tier, record=None, **extra):
        counts[kind] += 1
        if len(samples) < REPORT_MAX_SAMPLES:
            locator = {"path": f".agents/memory/{tier}_memory.md"}
            if record is not None:
                locator.update(line=record["line"], sha256=record["sha256"])
            samples.append({"kind": kind, **locator, **extra})

    for tier in ("core", "episodic", "archival"):
        health, content, failure = _report_tier(memory_dir, tier)
        if failure is not None:
            failures.append(failure)
        tiers[tier] = health
        if content is None or tier == "core":
            limited |= health["state"] == "size_limit"
            continue
        records, count = _report_records(content, tier)
        health.update(records_recognized=count, records_scanned=len(records))
        limited |= count > len(records)
        if tier == "episodic":
            continue
        comparisons, pairs_limited = _report_archival_candidates(records, candidate)
        limited |= pairs_limited
    available = all(t["state"] == "read" for t in tiers.values())
    return {
        "success": not failures,
        "schema_version": 1,
        "kind": "repository_memory_maintenance_report",
        "repo_scope": str(repo),
        "observed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "mode": "report_only",
        "side_effects": "none",
        "health": "failed"
        if failures
        else "complete"
        if available and not limited
        else "partial",
        "tiers": tiers,
        "candidate_changes": {
            "counts": counts,
            "samples": samples,
            "requires_review": True,
            "size_review": "unavailable_native_limit_not_observed",
        },
        "coverage": {
            "complete": available and not limited,
            "parser": "episode_and_archive_headings; legacy_entry_scope_tags",
            "samples_omitted": sum(counts.values()) - len(samples),
            "pair_comparisons": comparisons,
            "limits": {
                "file_bytes": REPORT_MAX_FILE_BYTES,
                "records_per_tier": REPORT_MAX_RECORDS,
                "pair_comparisons": REPORT_MAX_PAIRS,
                "candidate_samples": REPORT_MAX_SAMPLES,
            },
        },
        "schedule": {"observed": False, "last_run": None, "next_run": None},
        "failures": failures,
        "changes_applied": 0,
        "reversal": {
            "required": False,
            "receipt": None,
            "memory_changes_reversible_by_this_report": False,
            "reviewed_transition": "memory_lifecycle.py preview/apply/reverse",
        },
    }


def _log(msg: str, dry_run: bool = False) -> None:
    del dry_run
    prefix = "[REPORT-ONLY] "
    line = f"{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {prefix}{msg}"
    print(line)


def _read(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


# ── Trigram dedup utilities ───────────────────────────────────────────────────


def _trigrams(text: str) -> set[str]:
    s = re.sub(r"\s+", " ", text.lower().strip())
    if len(s) < 3:
        return {s}
    return {s[i : i + 3] for i in range(len(s) - 2)}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


# ── Episode splitting ─────────────────────────────────────────────────────────


def _split_episodes(content: str) -> tuple[str, list[tuple[str, str]]]:
    """Returns (preamble, [(header, body), ...])."""
    matches = list(EPISODE_RE.finditer(content))
    if not matches:
        return content, []
    preamble = content[: matches[0].start()]
    episodes = []
    for i, m in enumerate(matches):
        header = m.group(0)
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(content)
        body = content[start:end].lstrip("\n")
        episodes.append((header, body))
    return preamble, episodes


def _extract_first_sentence(episode_body: str) -> str:
    """Extract a one-liner summary from an episode body.
    Takes the first substantive bullet point or sentence."""
    for line in episode_body.splitlines():
        stripped = line.strip()
        if stripped.startswith("- **") and len(stripped) > 10:
            return stripped[:160]
        if stripped and not stripped.startswith("#") and len(stripped) > 20:
            return stripped[:160]
    return episode_body[:80].replace("\n", " ").strip()


# ── Archival entry splitting ──────────────────────────────────────────────────


def _split_entries(content: str) -> tuple[str, list[str]]:
    """Returns (preamble, [entry_block, ...])."""
    matches = list(ENTRY_RE.finditer(content))
    if not matches:
        return content, []
    preamble = content[: matches[0].start()]
    entries = []
    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(content)
        entries.append(content[start:end].rstrip())
    return preamble, entries


# ── TASK 1: Episodic compaction ───────────────────────────────────────────────


def compact_episodic(memory_dir: Path, dry_run: bool = False) -> int:
    """Report potential savings for a reviewed compaction; never write."""
    path = memory_dir / "episodic_memory.md"
    content = _read(path)
    if not content or len(content.encode()) <= CAP_EPISODIC:
        return 0

    original_size = len(content.encode())
    preamble, episodes = _split_episodes(content)
    if not episodes:
        return 0

    # Compress oldest 50%
    split_idx = len(episodes) // 2
    old_episodes = episodes[:split_idx]
    new_episodes = episodes[split_idx:]

    # One-liner summaries for old episodes
    compact_lines = ["\n### Compacted Episodes (auto-summarised by Librarian)\n"]
    for header, body in old_episodes:
        summary = _extract_first_sentence(body)
        compact_lines.append(f"- {header.lstrip('# ').strip()}: {summary}")

    new_content = preamble
    new_content += "\n".join(compact_lines) + "\n\n"
    for header, body in new_episodes:
        new_content += f"{header}\n{body}\n"

    new_size = len(new_content.encode())
    saved = original_size - new_size

    _log(
        f"Episodic compaction candidate: {original_size}B → {new_size}B "
        f"(potential {saved}B, {split_idx}/{len(episodes)} episodes); "
        "reviewed transaction required",
        dry_run,
    )
    return max(saved, 0)


# ── Legacy global hook compatibility ──────────────────────────────────────────


def promote_global_hooks(memory_dir: Path, dry_run: bool = False) -> int:
    """Compatibility no-op: memory promotion across repositories is disabled."""
    _log(
        "Global hook promotion is disabled; archival memory remains repository-local.",
        dry_run,
    )
    return 0


# ── TASK 3: Archival deduplication ───────────────────────────────────────────


def dedup_archival(memory_dir: Path, dry_run: bool = False) -> int:
    """Report near-duplicate archival entries (>70% trigram overlap).
    Comparison is done on the entry BODY only (header stripped) to avoid
    the entry number/title dominating the similarity score.
    Returns the number of candidates without changing either entry."""
    arch_path = memory_dir / "archival_memory.md"
    content = _read(arch_path)
    if not content:
        return 0

    _, entries = _split_entries(content)
    if len(entries) < 2:
        return 0

    def _body_only(entry: str) -> str:
        """Strip the ### Entry N: header line for comparison purposes."""
        lines = entry.splitlines()
        # Skip until past the header line
        body_lines = [line for line in lines if not line.startswith("### Entry")]
        return "\n".join(body_lines)

    kept = []
    kept_fps = []
    removed_count = 0

    for entry in entries:
        body = _body_only(entry)
        fp = _trigrams(body)
        is_dup = any(_jaccard(fp, kept_fp) > 0.70 for kept_fp in kept_fps)
        if is_dup:
            _log("  DUPLICATE CANDIDATE: archival record requires review", dry_run)
            removed_count += 1
        else:
            kept.append(entry)
            kept_fps.append(fp)

    if removed_count:
        _log(
            f"Deduplication candidates: {removed_count}; no entries removed",
            dry_run,
        )

    return removed_count


# ── TASK 4: Scope integrity ───────────────────────────────────────────────────


def check_scope_integrity(memory_dir: Path, dry_run: bool = False) -> int:
    """Report untagged archival entries without changing them."""
    arch_path = memory_dir / "archival_memory.md"
    content = _read(arch_path)
    if not content:
        return 0

    _, entries = _split_entries(content)
    tagged_count = 0

    for entry in entries:
        has_hook = GLOBAL_HOOK_RE.search(entry) or REPO_HOOK_RE.search(entry)
        if not has_hook:
            tagged_count += 1
            _log("  SCOPE TAG CANDIDATE: archival record requires review", dry_run)

    if tagged_count:
        _log(
            f"Scope integrity candidates: {tagged_count}; no tags inserted",
            dry_run,
        )

    return tagged_count


# ── TASK 5: Cap enforcement ───────────────────────────────────────────────────


def enforce_caps(memory_dir: Path, dry_run: bool = False) -> None:
    """Log violations of hard size caps. Does not truncate — just warns."""
    checks = [
        (memory_dir / "episodic_memory.md", CAP_EPISODIC, "episodic"),
        (memory_dir / "archival_memory.md", CAP_ARCHIVAL, "archival"),
    ]
    for path, cap, label in checks:
        if not path.exists():
            continue
        size = path.stat().st_size
        if size > cap:
            pct = int(size / cap * 100)
            _log(f"CAP VIOLATION: {label} is {size}B ({pct}% of {cap}B cap)", dry_run)
        else:
            _log(
                f"CAP OK: {label} {size}B / {cap}B ({int(size / cap * 100)}%)", dry_run
            )


# ── Main runner ───────────────────────────────────────────────────────────────


def run_for_repo(repo_path: str, dry_run: bool = False) -> None:
    repo_candidate = Path(repo_path).expanduser()
    if not repo_candidate.is_dir():
        _log(f"No .agents/memory/ found at {repo_candidate} — skipping", dry_run)
        return
    repo, memory_dir = _report_scope(repo_path)
    if not memory_dir.exists():
        _log(f"No .agents/memory/ found at {repo} — skipping", dry_run)
        return

    _log(f"=== Librarian run: {repo} ===", dry_run)

    results = []

    # Run all tasks
    saved = compact_episodic(memory_dir, dry_run)
    if saved > 0:
        results.append(f"episodic candidate (-{saved}B potential)")

    removed = dedup_archival(memory_dir, dry_run)
    if removed > 0:
        results.append(f"{removed} duplicate candidates")

    tagged = check_scope_integrity(memory_dir, dry_run)
    if tagged > 0:
        results.append(f"{tagged} scope-tag candidates")

    enforce_caps(memory_dir, dry_run)

    if results:
        summary = "; ".join(results)
        _log(f"Done: {summary}; no memory files changed", dry_run)
    else:
        _log("Done: no candidates; no memory files changed.", dry_run)


def find_all_repos() -> list[str]:
    """Detect all repos that have a .agents/memory/ directory under home."""
    home = Path.home()
    repos = []
    for candidate in home.iterdir():
        if candidate.is_dir() and (candidate / ".agents" / "memory").exists():
            repos.append(str(candidate))
    return repos


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="AnisGuard Librarian — report-only memory maintenance scanner"
    )
    parser.add_argument("--repo", type=str, help="Path to a single repo to process")
    parser.add_argument("--all", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--json",
        action="store_true",
        help="Bounded structured candidate and health report",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compatibility flag; every mode is already report-only",
    )
    args = parser.parse_args(argv)

    if args.all:
        parser.error(
            "--all is disabled; run the librarian for one explicit repository."
        )
    elif args.json:
        try:
            report = report_for_repo(args.repo or str(Path(__file__).parent.parent))
        except (OSError, ValueError) as exc:
            report = {
                "success": False,
                "schema_version": 1,
                "mode": "report_only",
                "side_effects": "none",
                "error": type(exc).__name__,
            }
        print(json.dumps(report, sort_keys=True, ensure_ascii=True))
        return 0 if report["success"] else 1
    elif args.repo:
        try:
            run_for_repo(args.repo, args.dry_run)
        except ValueError:
            print("Librarian refused unsafe repository memory path", file=sys.stderr)
            return 1
    else:
        # Default: run for the repo containing this script
        script_repo = str(Path(__file__).parent.parent.resolve())
        try:
            run_for_repo(script_repo, args.dry_run)
        except ValueError:
            print("Librarian refused unsafe repository memory path", file=sys.stderr)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
