#!/usr/bin/env python3
"""Prevent new Python complexity debt while existing hotspots are reduced."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPLEXITY_PATTERN = re.compile(r"`([^`]+)` is too complex \((\d+) > \d+\)")

# Zero complexity hotspots permitted across maintained Python sources
# (every function must satisfy Ruff C901 <= 10).
BASELINE: dict[tuple[str, str], int] = {}

EXCLUDED_PARTS = {
    ".agents",
    ".codex",
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".runtime",
    ".venv",
    "__pycache__",
    "node_modules",
    "release-bundle",
    "runtime",
    "logs",
    "drafts",
    "test-results",
    ".handoffs",
    ".plebalt",
}


def _source_files() -> list[str]:
    source_files: list[str] = []
    for directory, subdirectories, filenames in os.walk(ROOT, followlinks=False):
        subdirectories[:] = [
            name for name in subdirectories if name not in EXCLUDED_PARTS
        ]
        source_files.extend(
            str((Path(directory) / name).relative_to(ROOT))
            for name in filenames
            if name.endswith(".py")
        )
    return source_files


def _collect_complexity() -> dict[tuple[str, str], int]:
    source_files = _source_files()
    if not source_files:
        raise RuntimeError("No Python source files found for complexity scan")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--select",
            "C901",
            "--output-format",
            "json",
            *source_files,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode not in (0, 1) or (
        result.returncode == 1 and not result.stdout.strip()
    ):
        raise RuntimeError(result.stderr.strip() or "Ruff complexity scan failed")

    findings: dict[tuple[str, str], int] = {}
    for item in json.loads(result.stdout or "[]"):
        match = COMPLEXITY_PATTERN.fullmatch(item["message"])
        if not match:
            raise RuntimeError(f"Unexpected Ruff C901 message: {item['message']}")
        path = str(Path(item["filename"]).resolve().relative_to(ROOT))
        findings[(path, match.group(1))] = int(match.group(2))
    return findings


def main() -> int:
    try:
        current = _collect_complexity()
    except RuntimeError as exc:
        print(f"Complexity scan failed: {exc}", file=sys.stderr)
        return 2
    regressions = []
    for key, measured in sorted(current.items()):
        ceiling = BASELINE.get(key)
        if ceiling is None:
            regressions.append(f"new hotspot: {key[0]}::{key[1]} complexity={measured}")
        elif measured > ceiling:
            regressions.append(
                f"complexity increased: {key[0]}::{key[1]} {ceiling} -> {measured}"
            )

    print("Known complexity debt:")
    for (path, function), measured in sorted(current.items()):
        print(f"  {path}::{function} = {measured}")

    if regressions:
        print("\nComplexity gate failed:")
        for regression in regressions:
            print(f"  {regression}")
        return 1

    print(f"Complexity gate passed: {len(current)} known hotspots, no regression.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
