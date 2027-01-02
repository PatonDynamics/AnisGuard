"""Keep the maintained GitLab caller aligned with current build contracts."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = (ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8")
CI_SCRIPT = (ROOT / "scripts/ci.sh").read_text(encoding="utf-8")
CORE_TEST_SCRIPT = (ROOT / "scripts" / "linux" / "test-core.sh").read_text(
    encoding="utf-8"
)


def job_block(name):
    match = re.search(
        rf"(?ms)^{re.escape(name)}:\n(.*?)(?=^[A-Za-z0-9_-]+:\s*$|\Z)",
        PIPELINE,
    )
    assert match is not None, f"GitLab job is missing: {name}"
    return match.group(1)


def test_gitlab_python_matrix_starts_at_the_runtime_minimum():
    assert 'PYTHON_VERSION: ["3.11", "3.12", "3.13", "3.14"]' in PIPELINE
    assert 'PYTHON_VERSION: ["3.10"' not in PIPELINE


def test_source_lens_build_is_shared_with_package_consumers():
    source_lens = job_block("source-lens")
    assert "image: node:22-bookworm" in source_lens
    assert "npm ci --prefix tools/source-lens" in source_lens
    assert "npm test --prefix tools/source-lens" in source_lens
    assert "tools/source-lens/dist/" in source_lens
    for name in (
        "python-linux",
        "python-linux-arm64",
        "windows-build",
        "release-package",
    ):
        assert "job: source-lens" in job_block(name)


def test_python_and_frontend_jobs_build_and_share_the_bound_test_engine():
    for name, consumer in (
        ("python-linux", "scripts/ci.sh python"),
        ("python-linux-arm64", "scripts/ci.sh python"),
        ("frontend", "scripts/ci.sh frontend"),
    ):
        block = job_block(name)
        assert "scripts/ci.sh test-engine" in block
        assert "ANISGUARD_CI_ARTIFACT_DIR" in block
        assert "ANISGUARD_EXPERIMENTAL_CORE" in block
        assert consumer in block
        assert "gem-core-controller.build.json" in block


def test_windows_job_uses_platform_specific_tests_and_current_candidate_harness():
    windows = job_block("windows-build")
    assert (
        "python -m pytest -q tests/test_package_release.py tests/test_windows_compat.py"
        in windows
    )
    assert "python -m pytest -q\n" not in windows
    assert (
        "python scripts/package_release.py windows --native-binary gem-core.exe"
        in windows
    )
    assert "Test-AnisGuardWindows.ps1 -RequireNativeMcp" in windows
    assert "-PackagePath .\\release-bundle\\AnisGuard-Windows-candidate.zip" in windows
    assert "      - gem-core.exe" in windows


def test_release_job_consumes_real_native_artifacts_and_hashes_emitted_candidates():
    native = job_block("native-linux")
    release = job_block("release-package")
    assert "ANISGUARD_NATIVE_ARTIFACT_PATH" in native
    assert "release-bundle/gem-core" in native
    assert "      - release-bundle/gem-core" in native
    assert (
        'ANISGUARD_LINUX_NATIVE_BINARY="$CI_PROJECT_DIR/release-bundle/gem-core"'
        in release
    )
    assert 'ANISGUARD_WINDOWS_NATIVE_BINARY="$CI_PROJECT_DIR/gem-core.exe"' in release
    assert "ANISGUARD_RELEASE_CANDIDATE_DIR" in release
    assert "AnisGuard-Windows-candidate.zip" in release
    assert "AnisGuard-Linux-candidate.tar.gz" in release
    assert "sha256sum AnisGuard-Windows.zip" not in release
    assert "sha256sum AnisGuard-Linux.tar.gz" not in release
    assert 'windows --native-binary "$windows_native"' in CI_SCRIPT
    assert 'linux --native-binary "$linux_native"' in CI_SCRIPT
    assert "ANISGUARD_RELEASE_CANDIDATE_DIR" in CI_SCRIPT


def test_native_core_gate_preserves_existing_local_test_binaries():
    assert "mktemp -d" in CORE_TEST_SCRIPT
    assert "ANISGUARD_CORE_TEST_BINARY" in CORE_TEST_SCRIPT
    assert "Refusing to overwrite core test binary" in CORE_TEST_SCRIPT
    assert "-o tests/run_tests" not in CORE_TEST_SCRIPT
