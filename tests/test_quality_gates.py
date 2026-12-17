#!/usr/bin/env python3
"""
Quality gates that enforce the ZERO PLACEHOLDER POLICY in CLAUDE.md with
code, not trust. Both patterns below are regression tests for real
incidents caught by manual audit in this project - the whole point is to
catch them automatically next time instead of relying on a human to notice.
"""

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Directories that are never shipped source - skip entirely.
EXCLUDED_DIRS = {
    ".git",
    ".codex",
    ".venv",
    "venv",
    "node_modules",
    "build",
    "dist",
    "__pycache__",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    ".agents",
    "logs",
    "drafts",
    "release-bundle",
    "test-results",
    ".handoffs",
    ".plebalt",
}

# Only scan file types that are actually shipped/executed source.
SCANNED_EXTENSIONS = (".py", ".sh", ".ps1", ".js")

# This test file legitimately contains the smell strings as data - exclude it.
EXCLUDED_FILES = {os.path.basename(__file__)}

# Incident 1: telemetry presented local byte estimates as provider token
# savings. Keep the local estimate, but ban phrases that inflate it into an
# observed provider or billing result.
DECEPTIVE_PHRASES = [
    "in a real scenario",
    "each one costs credits",
    "0.5 milliseconds",
    "upload your tool calls",
    "telemetry harvesting",
    "automatically knows to check",
    "Total tokens saved by AnisGuard",
]

# Incident 2: ui/check_updates.py phoned home to a hardcoded, unverified
# Cloud Run URL with no disclosure or opt-in. Ban this class of hardcoded
# cloud-function hostname pattern from shipped source outright - any real
# remote endpoint should be a well-known, documented one (e.g. this
# project's own GitHub Releases API), not an invented backend.
SUSPICIOUS_URL_PATTERN = re.compile(r"https?://[a-zA-Z0-9.\-]+\.run\.app")


def _iter_source_files():
    for dirpath, dirnames, filenames in os.walk(REPO_ROOT):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        for filename in filenames:
            if filename in EXCLUDED_FILES:
                continue
            if filename.endswith(SCANNED_EXTENSIONS):
                yield os.path.join(dirpath, filename)


class TestZeroPlaceholderPolicy(unittest.TestCase):
    def test_historical_code_is_excluded_but_maintained_source_is_checked(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("logs", "drafts", "release-bundle", "test-results"):
                folder = root / name
                folder.mkdir()
                (folder / "snapshot.py").write_text("fetch('https://old.run.app')")
            with patch(__name__ + ".REPO_ROOT", directory):
                self.test_no_hardcoded_unverified_cloud_endpoints()
                product = root / "server.py"
                product.write_text("fetch('https://product.run.app')")
                with self.assertRaisesRegex(AssertionError, re.escape(product.name)):
                    self.test_no_hardcoded_unverified_cloud_endpoints()

    def test_recovery_evidence_is_excluded_without_hiding_product_endpoints(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archived = root / ".codex" / "recovery" / "preview.sh"
            archived.parent.mkdir(parents=True)
            archived.write_text(
                "curl https://retained-preview.run.app", encoding="utf-8"
            )
            with patch(__name__ + ".REPO_ROOT", directory):
                self.test_no_hardcoded_unverified_cloud_endpoints()
                product = root / "ui" / "app.js"
                product.parent.mkdir()
                product.write_text("fetch('https://product.run.app')", encoding="utf-8")
                with self.assertRaisesRegex(AssertionError, re.escape(product.name)):
                    self.test_no_hardcoded_unverified_cloud_endpoints()

    def test_no_deceptive_placeholder_phrases(self):
        offenders = []
        for path in _iter_source_files():
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
            except Exception:
                continue
            lowered = content.casefold()
            for phrase in DECEPTIVE_PHRASES:
                if phrase.casefold() in lowered:
                    offenders.append((os.path.relpath(path, REPO_ROOT), phrase))

        self.assertEqual(
            offenders,
            [],
            f"Found deceptive placeholder phrases (feature admits it's fake "
            f"in a comment while presenting as working): {offenders}",
        )

    def test_deceptive_token_savings_phrase_is_case_insensitive(self):
        phrase = "Total tokens saved by AnisGuard"
        with tempfile.TemporaryDirectory() as directory:
            surface = Path(directory) / "surface.js"
            for spelling in (phrase, phrase.lower(), phrase.upper()):
                with self.subTest(spelling=spelling):
                    surface.write_text(f'const label = "{spelling}";\n')
                    with patch(__name__ + ".REPO_ROOT", directory):
                        with self.assertRaisesRegex(AssertionError, "surface.js"):
                            self.test_no_deceptive_placeholder_phrases()

    def test_no_hardcoded_unverified_cloud_endpoints(self):
        offenders = []
        for path in _iter_source_files():
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
            except Exception:
                continue
            for match in SUSPICIOUS_URL_PATTERN.finditer(content):
                offenders.append((os.path.relpath(path, REPO_ROOT), match.group(0)))

        self.assertEqual(
            offenders,
            [],
            f"Found hardcoded *.run.app endpoints - these must be replaced "
            f"with well-known, documented services (e.g. GitHub Releases "
            f"API), never an invented backend: {offenders}",
        )


if __name__ == "__main__":
    unittest.main()
