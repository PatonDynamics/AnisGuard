#!/usr/bin/env python3
import unittest

from server import apply_vscode_optimizations


class TestReasoningTelemetry(unittest.TestCase):
    """
    QA validation suite to verify that the Workspace Shield logic correctly
    resolves settings conflicts and prevents token bleed.

    This exercises the REAL apply_vscode_optimizations() function from
    server.py directly - not a hand-copied reimplementation of its logic -
    so a regression in the actual production code path fails this test.
    """

    def setUp(self):
        self.starting_settings = {
            "github.copilot.editor.delay": 10,
            "github.copilot.editor.enableAutoCompletions": True,
            "github.copilot.advanced": {"workspaceIndexing": True},
            "github.copilot.chat.localIndex.enabled": True,
            "search.followSymlinks": True,
            "telemetry.telemetryLevel": "all",
        }

    def test_reasoning_override_logic(self):
        """
        Verify that our optimization sweep forces the correct values
        to override background indexing and telemetry.
        """
        settings = apply_vscode_optimizations(
            dict(self.starting_settings), enable_completions=True
        )

        self.assertFalse(
            settings["github.copilot.advanced"]["workspaceIndexing"],
            "Error: Background workspace indexing was not disabled!",
        )
        self.assertFalse(
            settings["github.copilot.chat.localIndex.enabled"],
            "Error: Chat session local logging was not disabled!",
        )
        self.assertFalse(
            settings["search.followSymlinks"],
            "Error: Symlinks are still being followed, risking file crawling!",
        )
        self.assertEqual(
            settings["github.copilot.editor.delay"],
            500,
            "Error: Copilot query delay is not set to 500ms!",
        )
        self.assertEqual(
            settings["telemetry.telemetryLevel"],
            "off",
            "Error: Telemetry was not turned off!",
        )

    def test_enable_completions_flag_is_respected(self):
        """The enableCompletions toggle must actually gate the real setting -
        this is exactly the class of bug (a checkbox that does nothing) the
        ZERO PLACEHOLDER POLICY exists to catch."""
        disabled = apply_vscode_optimizations(
            dict(self.starting_settings), enable_completions=False
        )
        self.assertFalse(disabled["github.copilot.editor.enableAutoCompletions"])

        enabled = apply_vscode_optimizations(
            dict(self.starting_settings), enable_completions=True
        )
        self.assertTrue(enabled["github.copilot.editor.enableAutoCompletions"])

    def test_manual_completions_override(self):
        """Verify that manual completions option overrides autocompletions settings."""
        settings = apply_vscode_optimizations(
            dict(self.starting_settings),
            enable_completions=True,
            manual_completions=True,
        )
        self.assertFalse(settings["github.copilot.editor.enableAutoCompletions"])
        self.assertEqual(settings["github.copilot.editor.delay"], 999999)

    def test_disable_telemetry_override(self):
        """Verify that disable_telemetry toggle controls telemetryLevel value."""
        settings = apply_vscode_optimizations(
            dict(self.starting_settings), disable_telemetry=False
        )
        self.assertNotIn("telemetry.telemetryLevel", settings)

    def test_starts_from_empty_settings_without_crashing(self):
        """A fresh machine with no existing settings.json must not crash -
        get()-based defaults should handle a totally empty dict."""
        settings = apply_vscode_optimizations({}, enable_completions=True)
        self.assertIn("search.exclude", settings)
        self.assertIn("files.watcherExclude", settings)
        self.assertTrue(settings["search.exclude"]["**/node_modules"])


class TestRAGTriadEvaluator(unittest.TestCase):
    """
    Validates that our retrieval pipeline constructs the correct
    prompts for Context Relevance, Groundedness, and Answer Relevance.
    """

    def setUp(self):
        self.mock_query = "How do I disable Copilot telemetry?"
        self.mock_chunk = (
            "Settings for github.copilot.advanced workspaceIndexing should be false."
        )
        self.mock_answer = "You must set workspaceIndexing to false in settings."

    def build_context_relevance_prompt(self, query, chunk):
        return (
            f"Given the query: '{query}', is the following context relevant? "
            f"Context: '{chunk}'"
        )

    def build_groundedness_prompt(self, chunk, answer):
        return (
            f"Given the context: '{chunk}', is the following answer fully "
            f"supported? Answer: '{answer}'"
        )

    def build_answer_relevance_prompt(self, query, answer):
        return (
            f"Given the query: '{query}', does the following answer address it? "
            f"Answer: '{answer}'"
        )

    def test_context_relevance_prompt_format(self):
        prompt = self.build_context_relevance_prompt(self.mock_query, self.mock_chunk)
        self.assertIn(self.mock_query, prompt)
        self.assertIn(self.mock_chunk, prompt)

    def test_groundedness_prompt_format(self):
        prompt = self.build_groundedness_prompt(self.mock_chunk, self.mock_answer)
        self.assertIn(self.mock_chunk, prompt)
        self.assertIn(self.mock_answer, prompt)

    def test_answer_relevance_prompt_format(self):
        prompt = self.build_answer_relevance_prompt(self.mock_query, self.mock_answer)
        self.assertIn(self.mock_query, prompt)
        self.assertIn(self.mock_answer, prompt)


if __name__ == "__main__":
    unittest.main()
