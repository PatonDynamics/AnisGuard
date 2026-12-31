"""Shared current-source native test executable."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _isolate_global_learning_env(
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    """Redirect global PDGD prior writes away from user HOME during pytest."""
    isolated_dir = tmp_path_factory.mktemp("anisguard-global-learning")
    prior_path = isolated_dir / "global_pdgd_prior.json"
    utility_path = isolated_dir / "global_tier_utility.json"
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(prior_path))
    monkeypatch.setenv("ANISGUARD_GLOBAL_TIER_UTILITY_PATH", str(utility_path))
    windows_path = isolated_dir / "model-windows-v1.json"
    monkeypatch.setenv("ANISGUARD_MODEL_WINDOWS_PATH", str(windows_path))
    # A server started by a test must not open a page on the user's desktop.
    monkeypatch.setenv("ANISGUARD_NO_BROWSER", "1")
    return prior_path


@pytest.fixture(scope="session")
def experimental_core_binary(tmp_path_factory: pytest.TempPathFactory) -> Path:
    configured = os.environ.get("ANISGUARD_EXPERIMENTAL_CORE")
    if configured:
        binary = Path(configured).expanduser().resolve(strict=True)
        if not binary.is_file():
            raise pytest.UsageError("ANISGUARD_EXPERIMENTAL_CORE must name a file")
        return binary

    binary = tmp_path_factory.mktemp("current-experimental-core") / "gem-core"
    subprocess.run(
        ["g++", "-std=c++17", "-O2", str(ROOT / "gem-core.cpp"), "-o", str(binary)],
        check=True,
        capture_output=True,
        text=True,
        timeout=180,
    )
    return binary
