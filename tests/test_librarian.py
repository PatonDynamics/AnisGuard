#!/usr/bin/env python3
"""
Tests for the Librarian Daemon (scripts/librarian.py).
Tests run in a temporary sandbox — no real memory files are modified.
"""

import importlib.util
import json
from pathlib import Path

import pytest

# Load the sibling tool without making scripts/ shadow repository modules.
_SPEC = importlib.util.spec_from_file_location(
    "librarian_under_test", Path(__file__).resolve().parents[1] / "scripts/librarian.py"
)
assert _SPEC and _SPEC.loader
librarian = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(librarian)

# ── Sandbox fixture ────────────────────────────────────────────────────────────


@pytest.fixture
def sandbox(tmp_path):
    """Create a temporary .agents/memory/ directory with realistic test files."""
    memory_dir = tmp_path / ".agents" / "memory"
    memory_dir.mkdir(parents=True)

    # Episodic memory — 17 bulky episodes, well over the 15KB cap
    # Each episode is ~1200 bytes so total is ~20KB
    episodes = []
    for i in range(1, 18):
        padding = "x" * 200  # Extra padding to ensure each episode is well over 1KB
        ep = (
            f"### Episode {i}: 2026-07-0{min(i, 9)} (Test Episode {i})\n"
            f"- **Action {i}a**: Modified server.py to add feature {i}. This "
            "involved significant refactoring of the HTTP handler.\n"
            f"- **Action {i}b**: Fixed a bug in gem-core indexing related to "
            f"episode {i}. The root cause was an off-by-one error in the BM25 "
            "IDF calculation.\n"
            f"- **Action {i}c**: Updated SESSION_HANDOFF.md with new state for "
            "future sessions to pick up without context loss.\n"
            f"- **Action {i}d**: Ran full test suite — 29/29 passing, no "
            "regressions introduced.\n"
            f"- **Action {i}e**: Updated the canonical ui/ frontend.\n"
            f"- **Action {i}f**: Updated episodic memory with this entry, "
            "tagged archival if new patterns discovered.\n"
            "- **Outcome**: Clean working state. All AnisGuard operations "
            "remain fully intact and operational.\n"
            f"- **Detail**: {padding}\n"
        )
        episodes.append(ep)
    episodic = (
        "# Episodic Memory\n\nThis file records session-by-session actions.\n\n"
        + "\n".join(episodes)
    )
    (memory_dir / "episodic_memory.md").write_text(episodic)
    # Sanity — must be over cap or subsequent compaction tests are vacuous
    assert (memory_dir / "episodic_memory.md").stat().st_size > librarian.CAP_EPISODIC

    # Archival memory — entries with both GLOBAL_HOOK and near-duplicate bodies
    archival = (
        "# Archival Memory\n\n"
        "### Entry 1: Global Pattern Entry\n"
        "# GLOBAL_HOOK\n"
        "Always use -LiteralPath in PowerShell to prevent wildcard bracket traps.\n"
        "- **Category:** Environment / PowerShell\n"
        "- **Keywords:** powershell, literalpath, windows\n"
        "- **Problem:** Bare -Path parameter causes wildcard errors on directory "
        "names with brackets.\n"
        "- **Fix:** Use -LiteralPath everywhere in filesystem cmdlets.\n\n"
        "### Entry 2: Server Port Binding\n"
        "- **Category:** Architecture\n"
        "- **Keywords:** server, port, binding, mutex\n"
        "- **Problem:** Duplicate server processes collide on port 8488.\n"
        "- **Fix:** PID-based file locking in server.py prevents multiple "
        "instances from binding the same port.\n\n"
        "### Entry 3: Another Global Pattern\n"
        "# GLOBAL_HOOK\n"
        "For Gemini 3.5+: freeze system prefix in prompt to protect KV-cache.\n"
        "- **Category:** Billing\n"
        "- **Keywords:** gemini, kv-cache, prompt caching, useAiCredits\n"
        "- **Problem:** KV-cache invalidation on model swap causes full-price "
        "prefill.\n"
        "- **Fix:** Keep useAiCredits true and separate frozen prefix from "
        "dynamic tail.\n\n"
        "### Entry 4: Server Port Binding (Duplicate)\n"
        "- **Category:** Architecture\n"
        "- **Keywords:** server, port, binding, mutex\n"
        "- **Problem:** Duplicate server processes collide on port 8488.\n"
        "- **Fix:** PID-based file locking in server.py prevents multiple "
        "instances from binding the same port.\n"
    )
    (memory_dir / "archival_memory.md").write_text(archival)

    # work_journal
    (memory_dir / "work_journal.md").write_text("# Work Journal\n\n")

    return memory_dir, tmp_path


@pytest.fixture
def global_memory(tmp_path, monkeypatch):
    """Patch global memory paths to sandbox directories."""
    g_dir = tmp_path / "global_memory"
    g_dir.mkdir()
    monkeypatch.setattr(librarian, "GLOBAL_MEMORY_DIR", g_dir)
    monkeypatch.setattr(librarian, "GLOBAL_CORE_PATH", g_dir / "global_core.md")
    monkeypatch.setattr(librarian, "GLOBAL_ARCH_PATH", g_dir / "global_archival.md")
    return g_dir


# ===========================================================================
# SECTION 1: Episode splitting
# ===========================================================================


class TestEpisodeSplitting:
    def test_splits_17_episodes(self, sandbox):
        memory_dir, _ = sandbox
        content = (memory_dir / "episodic_memory.md").read_text()
        preamble, episodes = librarian._split_episodes(content)
        assert len(episodes) == 17, f"Expected 17 episodes, got {len(episodes)}"

    def test_preamble_extracted(self, sandbox):
        memory_dir, _ = sandbox
        content = (memory_dir / "episodic_memory.md").read_text()
        preamble, episodes = librarian._split_episodes(content)
        assert "# Episodic Memory" in preamble

    def test_empty_content_returns_empty_list(self):
        preamble, episodes = librarian._split_episodes("")
        assert episodes == []

    def test_first_sentence_extraction(self):
        body = (
            "- **Action**: Modified server.py to add feature.\n"
            "- **Result**: Tests pass."
        )
        first = librarian._extract_first_sentence(body)
        assert "Modified server.py" in first
        assert len(first) <= 160


# ===========================================================================
# SECTION 2: Episodic compaction
# ===========================================================================


class TestEpisodicCompaction:
    def test_reports_potential_savings_without_writing(self, sandbox):
        memory_dir, _ = sandbox
        path = memory_dir / "episodic_memory.md"
        original = path.read_bytes()
        saved = librarian.compact_episodic(memory_dir, dry_run=False)
        assert saved > 0, "compact_episodic reported no potential savings"
        assert path.read_bytes() == original

    def test_preserves_every_episode_verbatim(self, sandbox):
        memory_dir, _ = sandbox
        path = memory_dir / "episodic_memory.md"
        original = path.read_text()
        librarian.compact_episodic(memory_dir, dry_run=False)
        assert path.read_text() == original

    def test_dry_run_does_not_modify_file(self, sandbox):
        memory_dir, _ = sandbox
        path = memory_dir / "episodic_memory.md"
        original = path.read_text()
        librarian.compact_episodic(memory_dir, dry_run=True)
        assert path.read_text() == original, "dry_run modified the file"

    def test_no_op_when_under_cap(self, sandbox):
        memory_dir, _ = sandbox
        # Write a tiny episodic file well under 15KB
        path = memory_dir / "episodic_memory.md"
        path.write_text(
            "# Episodic Memory\n\n### Episode 1: 2026-07-01 (Small)\n- tiny.\n"
        )
        saved = librarian.compact_episodic(memory_dir, dry_run=False)
        assert saved == 0, "compact_episodic should no-op when file is under cap"


# ===========================================================================
# SECTION 3: Global-memory isolation
# ===========================================================================


class TestGlobalMemoryIsolation:
    def test_global_hook_promotion_is_disabled(self, sandbox, global_memory):
        memory_dir, _ = sandbox
        count = librarian.promote_global_hooks(memory_dir, dry_run=False)
        assert count == 0
        assert not librarian.GLOBAL_ARCH_PATH.exists()
        content = (memory_dir / "archival_memory.md").read_text()
        assert "# GLOBAL_HOOK" in content, (
            "Local archival content was unexpectedly moved"
        )


# ===========================================================================
# SECTION 4: Archival deduplication
# ===========================================================================


class TestArchivalDedup:
    def test_reports_near_duplicate_without_removal(self, sandbox, global_memory):
        memory_dir, _ = sandbox
        path = memory_dir / "archival_memory.md"
        original = path.read_text()
        # Entry 2 and Entry 4 are near-duplicates (port collision/conflict)
        removed = librarian.dedup_archival(memory_dir, dry_run=False)
        assert removed >= 1, f"Expected ≥1 near-duplicate removed, got {removed}"
        assert path.read_text() == original

    def test_dry_run_no_modification(self, sandbox, global_memory):
        memory_dir, _ = sandbox
        path = memory_dir / "archival_memory.md"
        original = path.read_text()
        librarian.dedup_archival(memory_dir, dry_run=True)
        assert path.read_text() == original, "dry_run modified archival file"

    def test_no_false_positives(self, sandbox):
        """Distinct entries must not be deduplicated."""
        memory_dir, _ = sandbox
        # Write clearly distinct entries
        path = memory_dir / "archival_memory.md"
        path.write_text("""# Archival Memory

### Entry 1: Server Port
- **Category:** Architecture
- Port 8488 defined in server.py as the HTTP backend endpoint.

### Entry 2: PowerShell Safety
- **Category:** PowerShell
- Use -LiteralPath to prevent wildcard traps in filesystem cmdlets.
""")
        removed = librarian.dedup_archival(memory_dir, dry_run=False)
        assert removed == 0, f"False positive dedup: {removed} distinct entries removed"


# ===========================================================================
# SECTION 5: Scope integrity
# ===========================================================================


class TestScopeIntegrity:
    def test_reports_untagged_entries_without_writing(self, sandbox):
        memory_dir, _ = sandbox
        path = memory_dir / "archival_memory.md"
        path.write_text("""# Archival Memory

### Entry 1: Untagged Entry
- **Category:** Architecture
- Some architectural detail without any scope tag.

### Entry 2: Already Tagged
# REPO_HOOK
- **Category:** System
- Already has REPO_HOOK tag.
""")
        tagged = librarian.check_scope_integrity(memory_dir, dry_run=False)
        assert tagged == 1, f"Expected 1 entry tagged, got {tagged}"
        assert (
            path.read_text()
            == """# Archival Memory

### Entry 1: Untagged Entry
- **Category:** Architecture
- Some architectural detail without any scope tag.

### Entry 2: Already Tagged
# REPO_HOOK
- **Category:** System
- Already has REPO_HOOK tag.
"""
        )

    def test_does_not_retag_existing_hooks(self, sandbox):
        memory_dir, _ = sandbox
        path = memory_dir / "archival_memory.md"
        path.write_text("""# Archival Memory

### Entry 1: Has Global Hook
# GLOBAL_HOOK
- Already tagged globally.

### Entry 2: Has Repo Hook
# REPO_HOOK
- Already tagged as repo.
""")
        tagged = librarian.check_scope_integrity(memory_dir, dry_run=False)
        assert tagged == 0, "Re-tagged already-tagged entries"


# ===========================================================================
# SECTION 6: Cap enforcement
# ===========================================================================


class TestCapEnforcement:
    def test_reports_violation_without_truncating(self, sandbox, global_memory, capsys):
        memory_dir, _ = sandbox
        # Force an over-cap archival file
        path = memory_dir / "archival_memory.md"
        path.write_text("x" * (librarian.CAP_ARCHIVAL + 100))
        librarian.enforce_caps(memory_dir, dry_run=False)
        captured = capsys.readouterr()
        assert "CAP VIOLATION" in captured.out
        # File must NOT have been truncated (enforcement only warns)
        assert path.stat().st_size > librarian.CAP_ARCHIVAL

    def test_passes_healthy_files(self, sandbox, global_memory, capsys):
        memory_dir, _ = sandbox
        # Replace with tiny files
        for f in ["episodic_memory.md", "archival_memory.md"]:
            (memory_dir / f).write_text("# tiny\n")
        librarian.enforce_caps(memory_dir, dry_run=False)
        captured = capsys.readouterr()
        assert "CAP VIOLATION" not in captured.out


# ===========================================================================
# SECTION 7: Full run
# ===========================================================================


class TestFullRun:
    def test_full_run_reports_without_mutating_memory(self, sandbox, global_memory):
        memory_dir, repo_path = sandbox
        before = {path.name: path.read_bytes() for path in memory_dir.iterdir()}
        librarian.run_for_repo(str(repo_path), dry_run=False)
        after = {path.name: path.read_bytes() for path in memory_dir.iterdir()}
        assert after == before

    def test_work_journal_not_updated(self, sandbox, global_memory):
        memory_dir, repo_path = sandbox
        before = (memory_dir / "work_journal.md").read_bytes()
        librarian.run_for_repo(str(repo_path), dry_run=False)
        assert (memory_dir / "work_journal.md").read_bytes() == before

    def test_idempotent_second_run(self, sandbox, global_memory):
        """Running twice must not corrupt the files or raise."""
        memory_dir, repo_path = sandbox
        librarian.run_for_repo(str(repo_path), dry_run=False)
        after_first = {path.name: path.read_bytes() for path in memory_dir.iterdir()}
        librarian.run_for_repo(str(repo_path), dry_run=False)
        after_second = {path.name: path.read_bytes() for path in memory_dir.iterdir()}
        assert after_second == after_first


def test_structured_report_uses_locators_and_leaves_all_memory_unchanged(sandbox):
    memory_dir, repo = sandbox
    (memory_dir / "core_memory.md").write_text("# Core Memory\n")
    before = {path.name: path.read_bytes() for path in memory_dir.iterdir()}
    report = librarian.report_for_repo(str(repo))
    assert report["success"] and report["health"] == "complete"
    assert report["candidate_changes"]["counts"] == {
        "duplicate_review": 1,
        "scope_tag_review": 2,
    }
    assert report["changes_applied"] == 0
    assert report["schedule"] == {"observed": False, "last_run": None, "next_run": None}
    assert not report["reversal"]["required"]
    assert "Modified server.py" not in json.dumps(report)
    assert "Server Port Binding" not in json.dumps(report)
    assert {path.name: path.read_bytes() for path in memory_dir.iterdir()} == before


def test_structured_report_handles_current_episode_and_archive_headers(sandbox):
    memory_dir, repo = sandbox
    (memory_dir / "episodic_memory.md").write_text(
        "# Episodic Memory\n### Episode 2026-10-13T00:21:34Z\n- Summary: saved\n"
    )
    (memory_dir / "archival_memory.md").write_text(
        "# Archival Memory\n### Archived episode 29:\n- Summary: old\n"
        "### Lifecycle archive record-example:\n- Scope: repository\n"
    )
    report = librarian.report_for_repo(str(repo))
    assert report["tiers"]["episodic"]["records_recognized"] == 1
    assert report["tiers"]["archival"]["records_recognized"] == 2
    assert report["candidate_changes"]["counts"]["scope_tag_review"] == 0


def test_structured_report_absent_tiers_do_not_claim_successful_full_scan(tmp_path):
    before = list(tmp_path.iterdir())
    report = librarian.report_for_repo(str(tmp_path))
    assert report["success"] and report["health"] == "partial"
    assert not report["coverage"]["complete"]
    assert all(t["state"] == "absent" for t in report["tiers"].values())
    assert list(tmp_path.iterdir()) == before


@pytest.mark.parametrize("unsafe", ["symlink", "directory", "bad_utf8"])
def test_structured_report_marks_unreadable_tier_and_preserves_source(tmp_path, unsafe):
    memory_dir = tmp_path / ".agents/memory"
    memory_dir.mkdir(parents=True)
    path = memory_dir / "archival_memory.md"
    secret = tmp_path / "private-chat"
    secret.write_text("unreported-private-content")
    if unsafe == "symlink":
        path.symlink_to(secret)
    elif unsafe == "directory":
        path.mkdir()
    else:
        path.write_bytes(b"unreported-private-content\xff")
    report = librarian.report_for_repo(str(tmp_path))
    assert not report["success"] and report["health"] == "failed"
    assert report["tiers"]["archival"]["state"] == "failed"
    assert report["failures"][0]["tier"] == "archival"
    assert "unreported-private-content" not in json.dumps(report)
    assert secret.read_text() == "unreported-private-content"


def test_structured_report_refuses_linked_memory_directory(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    (repo / ".agents").symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError, match="repository_memory_link_refused"):
        librarian.report_for_repo(str(repo))


def test_structured_report_refuses_observed_read_drift(sandbox, monkeypatch):
    memory_dir, repo = sandbox
    target = memory_dir / "episodic_memory.md"
    original_stat = librarian.os.fstat
    changed = False

    def drift_after_open(descriptor):
        nonlocal changed
        observed = original_stat(descriptor)
        if not changed:
            changed = True
            target.write_text("external-current-bytes\n")
        return observed

    monkeypatch.setattr(librarian.os, "fstat", drift_after_open)
    report = librarian.report_for_repo(str(repo))
    assert report["failures"] == [
        {"tier": "episodic", "reason": "tier_changed_during_read"}
    ]
    assert target.read_text() == "external-current-bytes\n"


def test_structured_report_size_limit_skips_body_and_stays_read_only(sandbox):
    memory_dir, repo = sandbox
    path = memory_dir / "archival_memory.md"
    body = b"x" * (librarian.REPORT_MAX_FILE_BYTES + 1)
    path.write_bytes(body)
    report = librarian.report_for_repo(str(repo))
    assert report["health"] == "partial"
    assert report["tiers"]["archival"]["state"] == "size_limit"
    assert not report["coverage"]["complete"]
    assert "sha256" not in report["tiers"]["archival"]
    assert report["tiers"]["archival"]["over_cap"] is None
    assert report["tiers"]["archival"]["legacy_comparison"]["above_threshold"] is True
    assert path.read_bytes() == body


def test_structured_report_records_pairs_and_output_are_bounded(sandbox, monkeypatch):
    memory_dir, repo = sandbox
    monkeypatch.setattr(librarian, "REPORT_MAX_RECORDS", 8)
    monkeypatch.setattr(librarian, "REPORT_MAX_PAIRS", 3)
    monkeypatch.setattr(librarian, "REPORT_MAX_SAMPLES", 2)
    (memory_dir / "archival_memory.md").write_text(
        "\n".join(f"### Entry {i}:\nunique {'abcdefgh'[i]}\n" for i in range(8))
    )
    report = librarian.report_for_repo(str(repo))
    assert report["coverage"]["pair_comparisons"] == 3
    assert report["health"] == "partial"
    assert len(report["candidate_changes"]["samples"]) == 2
    assert report["coverage"]["samples_omitted"] > 0
    assert report["tiers"]["episodic"]["records_scanned"] == 8
    assert report["tiers"]["episodic"]["records_recognized"] == 17


def test_native_archive_size_does_not_inherit_legacy_archival_cap(tmp_path):
    memory = tmp_path / ".agents/memory"
    memory.mkdir(parents=True)
    path = memory / "archival_memory.md"
    body = "### Archived episode 29:\n- Summary: reviewed archive\n" + "x" * 12000
    path.write_text(body)
    report = librarian.report_for_repo(str(tmp_path))
    tier = report["tiers"]["archival"]
    assert tier["bytes"] > librarian.CAP_ARCHIVAL
    assert tier["cap_bytes"] is None and tier["over_cap"] is None
    assert tier["cap_observed"] is False
    assert tier["legacy_comparison"]["above_threshold"] is True
    assert tier["legacy_comparison"]["canonical_limit"] is False
    assert not tier["legacy_comparison"]["size_candidate_generated"]
    assert report["candidate_changes"]["counts"] == {
        "duplicate_review": 0,
        "scope_tag_review": 0,
    }
    assert path.read_text() == body


def test_native_episode_size_does_not_inherit_legacy_episodic_cap(sandbox):
    memory, repo = sandbox
    size = (memory / "episodic_memory.md").stat().st_size
    assert librarian.CAP_EPISODIC < size < 24 * 1024
    report = librarian.report_for_repo(str(repo))
    tier = report["tiers"]["episodic"]
    assert tier["legacy_comparison"]["above_threshold"] is True
    assert tier["cap_bytes"] is None and tier["over_cap"] is None
    assert report["candidate_changes"]["size_review"] == (
        "unavailable_native_limit_not_observed"
    )


def test_json_cli_failure_is_machine_readable_and_nonzero(sandbox, capsys):
    memory_dir, repo = sandbox
    (memory_dir / "archival_memory.md").write_bytes(b"\xff")
    assert librarian.main(["--json", "--repo", str(repo)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["failures"] == [{"tier": "archival", "reason": "UnicodeDecodeError"}]


@pytest.mark.parametrize("linked_path", [".agents", ".agents/memory"])
def test_text_cli_refuses_linked_memory_without_printing_archive_bodies(
    tmp_path, capsys, linked_path
):
    repo = tmp_path / "repo"
    external = tmp_path / "external"
    repo.mkdir()
    external.mkdir()
    if linked_path == ".agents":
        (external / "memory").mkdir()
        memory_target = external / "memory"
        (repo / ".agents").symlink_to(external, target_is_directory=True)
    else:
        (repo / ".agents").mkdir()
        (repo / ".agents" / "memory").symlink_to(external, target_is_directory=True)
        memory_target = external
    (memory_target / "archival_memory.md").write_text(
        "### Entry 1: private-alpha\nprivate-sentinel-alpha\n\n"
        "### Entry 2: private-beta\nprivate-sentinel-beta\n"
    )

    assert librarian.main(["--repo", str(repo)]) == 1
    captured = capsys.readouterr()
    assert "refused unsafe repository memory path" in captured.err
    assert "private-sentinel-alpha" not in captured.out + captured.err
    assert "private-sentinel-beta" not in captured.out + captured.err


def test_text_cli_reports_candidates_from_local_memory_without_bodies(tmp_path, capsys):
    repo = tmp_path / "repo"
    memory = repo / ".agents" / "memory"
    memory.mkdir(parents=True)
    (memory / "archival_memory.md").write_text(
        "### Entry 1: local review\nlocal-private-body\n"
    )

    assert librarian.main(["--repo", str(repo)]) is None
    output = capsys.readouterr().out
    assert "SCOPE TAG CANDIDATE" in output
    assert "Scope integrity candidates: 1" in output
    assert "local-private-body" not in output


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
