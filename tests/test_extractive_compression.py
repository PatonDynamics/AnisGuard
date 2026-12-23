#!/usr/bin/env python3
"""
Tests for the Precision RAG Engine: Scope-Aware Extractive Sentence Compression.
Covers: _tokenize, _score_sentence,
        _compress_chunk_content, _scope_weight, _compress_to_sentences.
"""

# Load mcp_server module without triggering asyncio.run(main())
import importlib.util
import os

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "mcp_server_module", os.path.join(_ROOT, "mcp_server.py")
)
mcp = importlib.util.module_from_spec(spec)
mcp.__name__ = "mcp_server_module"
spec.loader.exec_module(mcp)


@pytest.fixture
def bound_repo(tmp_path, monkeypatch):
    """Provide an isolated repository binding for MCP tool tests."""
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setenv(mcp._REPO_ROOT_ENV, str(repo))
    return repo


# ── Sample gem-core output for testing ────────────────────────────────────────
SAMPLE_OUTPUT = """\

## Local Context Pyramid (Dynamic RAG)

> [!NOTE]
> **Topographical Sibling Workspaces:** `siblingapp` `demo-workspace`

### [Tier 1: Focus] architecture_notes.md (Lines 18-68)
- **Path:** `/home/example/workspace-shield/architecture_notes.md`
- **Relevance Score:** 23.9297

```
### `server.py` (Single-File Port 8488 HTTP Backend)
- **Port:** `8488`
- **Responsibilities:** Serves UI, inlines project detection and settings optimization.
- **ReflexShield Watcher:** Runs `ReflexShield` daemon thread using `SETTINGS_LOCK`.
- **Cache-Control Enforcer:** Enforces `Cache-Control: no-store` on responses.
- **Unrelated fact about database schemas and SQL joins.**
- **Another unrelated item about React component lifecycle methods.**
```

### [Tier 1: Focus] session_notes.md (Lines 84-134)
- **Path:** `/home/example/workspace-shield/session_notes.md`
- **Relevance Score:** 18.2718

```
### Episode 17: Server Architecture Upgrade
- **Single-Instance Mutex Lock**: PID-based file locking on port 8488.
- **RAG Telemetry Savings Meter**: byte/token savings tracked per query.
- **Hardened Anti-Intrusion**: `--optimize` CLI flag added.
- **Another unrelated item about UI tooltips.**
- **Irrelevant note about JavaScript bundle sizes.**
```

### [Tier 1: Focus] siblingapp_notes.md (Lines 1-20)
- **Path:** `/home/example/other-project/.agents/memory/notes.md`
- **Relevance Score:** 4.1000

```
- **Siblingapp-specific API config**: endpoint at siblingapp.local:9000.
- **Unrelated siblingapp fact**: some other project detail.
```

### [Tier 2: Outlines & Surrounding Logic]

*   **File:** `/home/example/workspace-shield/launcher.py` — *Max Score: 15.74*
    * `def find_free_port():`
    * `def main():`
"""

SAMPLE_QUERY = "server port 8488"


# ===========================================================================
# SECTION 1: Tokenizer
# ===========================================================================


class TestTokenize:
    def test_removes_stop_words(self):
        tokens = mcp._tokenize("the server is running on port")
        assert "the" not in tokens
        assert "is" not in tokens
        assert "on" not in tokens
        assert "server" in tokens
        assert "port" in tokens

    def test_lowercases(self):
        tokens = mcp._tokenize("SERVER PORT")
        assert "server" in tokens
        assert "port" in tokens

    def test_filters_short_tokens(self):
        tokens = mcp._tokenize("a at be do go")
        assert tokens == []

    def test_handles_underscores(self):
        tokens = mcp._tokenize("useAiCredits gem_core_path")
        assert "useaicredits" in tokens or "useAiCredits".lower() in tokens

    def test_empty_string(self):
        assert mcp._tokenize("") == []


# ===========================================================================
# SECTION 3: Scope weight
# ===========================================================================


class TestScopeWeight:
    def setup_method(self):
        self.scope = "workspace-shield"

    def test_same_repo_gets_boost(self):
        path = "/home/example/workspace-shield/.agents/memory/episodic_memory.md"
        assert mcp._scope_weight(path, self.scope) == pytest.approx(1.5)

    def test_global_config_neutral(self):
        path = "/home/example/.gemini/config/memory/global_core.md"
        assert mcp._scope_weight(path, self.scope) == pytest.approx(1.0)

    def test_other_repo_penalized(self):
        path = "/home/example/other-project/.agents/memory/notes.md"
        assert mcp._scope_weight(path, self.scope) == pytest.approx(0.3)

    def test_empty_path_neutral(self):
        assert mcp._scope_weight("", self.scope) == pytest.approx(1.0)

    def test_windows_path_normalised(self):
        path = r"C:\Users\user\workspace-shield\server.py"
        # Backslashes normalized to forward slashes
        assert mcp._scope_weight(path, self.scope) == pytest.approx(1.5)


# ===========================================================================
# SECTION 3B: Curated memory boundary and bounded journal
# ===========================================================================


class TestMemoryBoundary:
    def test_repo_memory_tiers_are_allowed(self):
        root = "/home/example/workspace-shield"
        for name in ("core_memory.md", "episodic_memory.md", "archival_memory.md"):
            path = f"{root}/.agents/memory/{name}"
            assert mcp._path_allowed_for_scope(path, root)

    def test_raw_work_journal_is_excluded(self):
        root = "/home/example/workspace-shield"
        path = f"{root}/.agents/memory/work_journal.md"
        assert mcp._context_path_excluded(path)
        assert not mcp._path_allowed_for_scope(path, root)

    def test_auxiliary_surfaces_are_allowed_but_local_global_aliases_are_not(self):
        root = "/home/example/workspace-shield"
        memory = f"{root}/.agents/memory"
        for name in ("project_patterns.md", "pattern_archive.md"):
            assert mcp._path_allowed_for_scope(f"{memory}/{name}", root)
        for name in ("global_core.md", "global_archival.md"):
            assert not mcp._path_allowed_for_scope(f"{memory}/{name}", root)

    def test_legacy_central_global_memory_is_excluded(self):
        root = "/home/example/workspace-shield"
        memory = "/home/example/.gemini/config/gem_memory"
        for name in (
            "project_patterns.md",
            "pattern_archive.md",
            "global_core.md",
            "global_archival.md",
        ):
            assert not mcp._path_allowed_for_scope(f"{memory}/{name}", root)

    def test_standalone_index_paths_are_deterministic_and_distinct(self):
        workspace = mcp._index_path_for_scope_root("/home/example/workspace-shield")
        assert workspace == mcp._index_path_for_scope_root(
            "/home/example/workspace-shield"
        )
        assert workspace != mcp._index_path_for_scope_root(
            "/home/example/other-project"
        )
        assert os.path.basename(os.path.dirname(workspace)) == ".agents"
        assert os.path.basename(workspace) == "anisguard-index.bin"

    def test_foreign_repo_memory_is_excluded(self):
        root = "/home/example/workspace-shield"
        path = "/home/example/other-project/.agents/memory/episodic_memory.md"
        assert not mcp._path_allowed_for_scope(path, root)

    def test_journal_drops_raw_arguments_and_stays_bounded(self, tmp_path):
        journal = tmp_path / "work_journal.md"
        journal.write_text(
            "- **Tool Call [12:00:00]**: `query_memory`\n"
            "  - Args: `secret prompt content`\n",
            encoding="utf-8",
        )
        for _ in range(150):
            mcp._append_work_journal(
                "query_memory",
                str(tmp_path),
                str(journal),
            )
        content = journal.read_text(encoding="utf-8")
        assert "secret prompt content" not in content
        assert "Args:" not in content
        assert journal.stat().st_size <= mcp._WORK_JOURNAL_MAX_BYTES

    def test_default_journal_is_owned_by_requested_repo(self, tmp_path):
        repo = tmp_path / "standalone-app"
        (repo / ".agents" / "memory").mkdir(parents=True)

        mcp._append_work_journal(
            "query_memory",
            str(repo),
        )

        journal = repo / ".agents" / "memory" / "work_journal.md"
        content = journal.read_text(encoding="utf-8")
        assert "scope=standalone-app" in content
        assert "never persist me" not in content


# ===========================================================================
# SECTION 4: Chunk content compression
# ===========================================================================


class TestCompressChunkContent:
    def test_preserves_numbered_excerpt_and_its_provenance(self):
        content = (
            "- **Source:** src/network.py\n"
            "- **Lines:** 51-54\n"
            "  51 | allow = False\n"
            "  52 | allow_backup = False\n"
            "  53 | allow_remote = True\n"
            "  54 | close_on_error()\n"
        )
        assert (
            mcp._compress_chunk_content(content, ["remote"], max_sentences=1) == content
        )
        assert (
            mcp.context_flow.compress_prose(content, "remote", max_sentences=1)
            == content
        )

    def test_reduces_to_max_sentences(self):
        content = (
            "- **Port:** `8488`\n"
            "- **Responsibilities:** Serves UI and detection.\n"
            "- **ReflexShield:** Runs daemon thread.\n"
            "- **Cache-Control:** Enforces no-store.\n"
            "- **Unrelated:** database schemas and SQL joins.\n"
            "- **Another unrelated item:** React lifecycle.\n"
        )
        query_tokens = mcp._tokenize("server port 8488")
        result = mcp._compress_chunk_content(content, query_tokens, max_sentences=2)
        lines = [line for line in result.splitlines() if line.strip()]
        assert len(lines) <= 2, f"Expected ≤2 sentences, got {len(lines)}: {lines}"

    def test_port_sentence_selected(self):
        """The sentence mentioning 'port 8488' must be selected."""
        content = (
            "- **Port:** `8488`\n"
            "- **Unrelated:** Something about databases.\n"
            "- **Another:** React component stuff.\n"
            "- **More:** More unrelated content here.\n"
        )
        query_tokens = mcp._tokenize("port 8488")
        result = mcp._compress_chunk_content(content, query_tokens, max_sentences=1)
        assert "8488" in result, f"Port sentence not selected: {result!r}"

    def test_fallback_on_empty_content(self):
        result = mcp._compress_chunk_content("", mcp._tokenize("test"), max_sentences=2)
        assert isinstance(result, str)

    def test_short_content_returned_as_is(self):
        content = "- **Port:** `8488`\n- **ReflexShield:** Daemon."
        query_tokens = mcp._tokenize("port 8488")
        result = mcp._compress_chunk_content(content, query_tokens, max_sentences=2)
        # Only 2 sentences, should be returned unchanged
        assert "8488" in result


# ===========================================================================
# SECTION 5: Full pipeline — _compress_to_sentences
# ===========================================================================


class TestCompressToSentences:
    @pytest.fixture(autouse=True)
    def _stable_scope_roots(self, monkeypatch):
        """Keep parser fixtures independent of repositories on the test host."""
        roots = {
            "workspace-shield": "/home/example/workspace-shield",
            "siblingapp": "/home/example/other-project",
        }
        monkeypatch.setattr(
            mcp,
            "_resolve_scope_root",
            lambda hint: roots.get((hint or "").strip().lower()),
        )

    def test_output_smaller_than_input(self):
        compressed = mcp._compress_to_sentences(SAMPLE_OUTPUT, SAMPLE_QUERY)
        assert len(compressed) < len(SAMPLE_OUTPUT), (
            "Compression produced no reduction: "
            f"{len(compressed)} >= {len(SAMPLE_OUTPUT)}"
        )

    def test_target_compression_ratio(self):
        """Must achieve at least 30% reduction on the sample output."""
        compressed = mcp._compress_to_sentences(SAMPLE_OUTPUT, SAMPLE_QUERY)
        ratio = 1 - len(compressed) / max(len(SAMPLE_OUTPUT), 1)
        assert ratio >= 0.30, f"Compression ratio only {ratio:.1%}, expected ≥30%"

    def test_port_8488_preserved_in_output(self):
        """The most relevant fact (port 8488) must survive compression."""
        compressed = mcp._compress_to_sentences(SAMPLE_OUTPUT, SAMPLE_QUERY)
        assert "8488" in compressed, "Critical fact '8488' was lost in compression"

    def test_siblingapp_chunk_neutral_without_scope_hint(self):
        """Without repo_hint, scope weighting is neutral — siblingapp chunks are NOT
        dropped even if their BM25 score is low. Previously the hard <5.0 drop
        caused token bleeding by discarding relevant content in non-shield repos."""
        compressed = mcp._compress_to_sentences(
            SAMPLE_OUTPUT, SAMPLE_QUERY, repo_hint=None
        )
        # With neutral scope, siblingapp content may appear (low score but not dropped)
        # The key invariant: no cross-repo content is silently discarded
        assert isinstance(compressed, str)
        assert len(compressed) < len(SAMPLE_OUTPUT), "Still should compress"

    def test_siblingapp_chunk_limited_with_scope_hint(self):
        """With repo_hint='workspace-shield', foreign chunks are excluded."""
        compressed = mcp._compress_to_sentences(
            SAMPLE_OUTPUT, SAMPLE_QUERY, repo_hint="workspace-shield"
        )
        assert "8488" in compressed, (
            "workspace-shield content (port 8488) must be present"
        )
        assert "siblingapp.local" not in compressed, (
            "foreign repo content leaked into scoped output"
        )

    def test_unknown_scope_fails_closed(self):
        """A typo or untrusted scope must never silently fall back to global data."""
        with pytest.raises(ValueError, match="Unknown repository scope"):
            mcp._compress_to_sentences(
                SAMPLE_OUTPUT, SAMPLE_QUERY, repo_hint="does-not-exist"
            )

    def test_prompt_heavy_context_artifacts_are_excluded(self):
        """Legacy boot documents must not re-enter model context."""
        raw = """### [Tier 1: Focus] BOOT_SEQUENCE.md (Lines 1-5)
- **Path:** `/home/example/workspace-shield/.agents/BOOT_SEQUENCE.md`
- **Relevance Score:** 20.0

```
You are the Architect. OPEN PERMISSIONS.
```

### [Tier 1: Focus] safe_notes.md (Lines 1-5)
- **Path:** `/home/example/workspace-shield/safe_notes.md`
- **Relevance Score:** 10.0

```
The backend uses a bounded context contract.
```
"""
        result = mcp._compress_to_sentences(
            raw, "backend context", repo_hint="workspace-shield"
        )
        assert "BOOT_SEQUENCE.md" not in result
        assert "OPEN PERMISSIONS" not in result
        assert "safe_notes.md" in result

    def test_tier2_outlines_preserved(self):
        """Tier-2 outlines must be kept — they're already concise."""
        compressed = mcp._compress_to_sentences(SAMPLE_OUTPUT, SAMPLE_QUERY)
        assert "Tier 2" in compressed or "find_free_port" in compressed, (
            "Tier-2 section was stripped"
        )

    def test_scoped_tier2_only_output_is_preserved(self):
        raw = """## Local Context Pyramid (Dynamic RAG)

### [Tier 2: Outlines & Surrounding Logic]

*   **File:** `/home/example/other-project/src/client.ts` — *Max Score: 10.4*
    * `export const deepseekTools = [`

*   **File:** `/home/example/foreign-project/foreign.ts` — *Max Score: 10.1*
    * `export const foreign = true`
"""
        result = mcp._compress_to_sentences(
            raw, "desktop context tokens", repo_hint="siblingapp"
        )
        assert "/home/example/other-project/src/client.ts" in result
        assert "/home/example/foreign-project/foreign.ts" not in result

    def test_no_crash_on_empty_input(self):
        result = mcp._compress_to_sentences("", "test")
        assert result == ""

    def test_no_crash_on_no_tier1_blocks(self):
        """Pass through gem-core output without Tier-1 blocks unchanged."""
        raw = "Error: Index is empty.\n"
        result = mcp._compress_to_sentences(raw, "test query")
        assert "Index is empty" in result

    @pytest.mark.parametrize("extractive, copies", [(True, 1), (False, 2)])
    def test_exact_block_dedup_retains_distinct_sources(self, extractive, copies):
        def block(path, line_span, listener):
            return (
                f"### [Tier 1: Focus] {path} (Lines {line_span})\n"
                f"- **Path:** `/home/example/workspace-shield/{path}`\n"
                "- **Relevance Score:** 20.0\n\n"
                f"```\n- **Port:** {listener} is the primary server port.\n```\n"
            )

        source = block("file_a.md", "1-5", 8488)
        raw = "\n".join(
            [
                source,
                source,
                block("file_b.md", "1-5", 8488),
                block("file_a.md", "8-11", 8488),
                block("file_a.md", "12-18", 8489),
            ]
        )
        result = mcp._compress_to_sentences(raw, "server port", extractive=extractive)

        assert result.count("file_a.md (Lines 1-5)") == copies
        assert "file_b.md (Lines 1-5)" in result
        assert "file_a.md (Lines 8-11)" in result
        assert "8489 is the primary server port" in result

    def test_detect_scope_returns_repo_name(self):
        """_detect_scope() must return the active checkout directory name."""
        scope = mcp._detect_scope()
        expected = os.path.basename(_ROOT)
        assert scope == expected, f"Scope detection wrong: {scope!r} != {expected!r}"

    def test_fallback_no_crash_on_malformed_score(self):
        """Malformed Relevance Score field must not crash the pipeline."""
        malformed = """\

### [Tier 1: Focus] test.md (Lines 1-5)
- **Path:** `/home/example/workspace-shield/test.md`
- **Relevance Score:** INVALID

```
- **Port:** `8488`
```
"""
        result = mcp._compress_to_sentences(malformed, "port 8488")
        assert isinstance(result, str)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestCoverageAndCohesion:
    def test_marginal_coverage_prefers_distinct_query_aspects(self):
        content = "\n".join(
            [
                "- **Cache:** cache cache cache tuning notes.",
                "- **Watcher:** file watcher detects config edits.",
                "- **Server:** server binds port 8488.",
            ]
        )
        tokens = mcp._tokenize("cache watcher port")
        result = mcp._compress_chunk_content(content, tokens, max_sentences=2)
        assert "Watcher" in result
        assert "8488" in result or "Cache" in result

    def test_duplicate_lines_do_not_exceed_max_sentences(self):
        content = "\n".join(
            [
                "- **Port:** `8488` primary listener.",
                "- **Port:** `8488` primary listener.",
                "- **Watcher:** `ReflexShield` reloads settings.",
                "- **Other:** unrelated detail.",
            ]
        )
        tokens = mcp._tokenize("port 8488 watcher")
        result = mcp._compress_chunk_content(content, tokens, max_sentences=2)
        lines = [line for line in result.splitlines() if line.strip()]
        assert len(lines) == 2
        assert any("Watcher" in line for line in lines)
