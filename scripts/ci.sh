#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-python3}"
GROUP="${1:-all}"

cd "$ROOT"

require_tool() {
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "Required CI tool is unavailable: $1" >&2
        exit 1
    fi
}

run_fast() {
    require_tool "$PYTHON"
    require_tool git
    "$PYTHON" scripts/generate_capability_docs.py --check
    "$PYTHON" -m ruff format --check .
    "$PYTHON" -m ruff check .
    "$PYTHON" scripts/check_complexity.py
    "$PYTHON" scripts/check_release_metadata.py
    git diff --check
}

cleanup_ci_test_engine() {
    local result=$?
    if [[ -n "${anisguard_ci_owned_test_engine_dir:-}" ]]; then
        if [[ "$result" -eq 0 ]]; then
            rm -rf -- "$anisguard_ci_owned_test_engine_dir"
        else
            printf 'CI failed; retained owned test-engine evidence at %s\n' \
                "$anisguard_ci_owned_test_engine_dir" >&2
        fi
    fi
}

build_experimental_test_core() {
    local compiler="${CXX:-g++}"
    local build_dir
    require_tool "$PYTHON"
    if [[ -n "${ANISGUARD_CI_ARTIFACT_DIR:-}" ]]; then
        build_dir="$ANISGUARD_CI_ARTIFACT_DIR"
        mkdir -p "$build_dir"
    else
        build_dir="$(mktemp -d /tmp/anisguard-ci-test-engine.XXXXXX)"
        anisguard_ci_owned_test_engine_dir="$build_dir"
        trap cleanup_ci_test_engine EXIT
    fi

    local binary="$build_dir/gem-core-controller"
    local manifest="$build_dir/gem-core-controller.build.json"
    if [[ -e "$binary" || -e "$manifest" ]]; then
        echo "Refusing to overwrite existing CI test-engine artifacts in $build_dir" >&2
        return 1
    fi
    require_tool "$compiler"
    "$PYTHON" scripts/ci_test_engine.py build \
        --source "$ROOT/gem-core.cpp" \
        --output-dir "$build_dir" \
        --compiler "$compiler"
    export ANISGUARD_EXPERIMENTAL_CORE="$binary"
}

verify_experimental_test_core() {
    local binary="${ANISGUARD_EXPERIMENTAL_CORE}"
    if [[ ! -f "$binary" || ! -x "$binary" ]]; then
        echo "ANISGUARD_EXPERIMENTAL_CORE is missing or not executable: $binary" >&2
        return 1
    fi
    local manifest
    manifest="$(dirname -- "$binary")/gem-core-controller.build.json"
    if [[ ! -f "$manifest" ]]; then
        if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
            echo "CI test engine is missing its source/compiler/hash manifest: $manifest" >&2
            return 1
        fi
        echo "Using explicit ANISGUARD_EXPERIMENTAL_CORE without a build manifest: $binary" >&2
        return 0
    fi

    local compiler="${CXX:-g++}"
    require_tool "$compiler"
    require_tool "$PYTHON"
    "$PYTHON" scripts/ci_test_engine.py verify \
        --source "$ROOT/gem-core.cpp" \
        --binary "$binary" \
        --manifest "$manifest" \
        --compiler "$compiler"
}

ensure_experimental_test_core() {
    if [[ -z "${ANISGUARD_EXPERIMENTAL_CORE:-}" ]]; then
        build_experimental_test_core
    fi
    verify_experimental_test_core
}

run_python() {
    run_fast
    ensure_experimental_test_core
    if [[ -f "$(dirname -- "$ANISGUARD_EXPERIMENTAL_CORE")/gem-core-controller.build.json" ]]; then
        "$PYTHON" scripts/ci_test_engine.py stage-runtime \
            --source "$ROOT/gem-core.cpp" \
            --binary "$ANISGUARD_EXPERIMENTAL_CORE" \
            --compiler "${CXX:-g++}"
    fi
    "$PYTHON" -m pip_audit -r requirements.txt
    if "$PYTHON" -c "import xdist" >/dev/null 2>&1; then
        "$PYTHON" -m pytest -q -n auto --dist loadfile
    else
        "$PYTHON" -m pytest -q
    fi
    "$PYTHON" scripts/evaluate_conversation_continuity.py
}

run_frontend() {
    require_tool npm
    require_tool node
    ensure_experimental_test_core
    "$PYTHON" scripts/ci_test_engine.py stage-runtime \
        --source "$ROOT/gem-core.cpp" \
        --binary "$ANISGUARD_EXPERIMENTAL_CORE" \
        --compiler "${CXX:-g++}"
    npm ci
    npm run check:source-map-viewer
    npm run lint
    npm run format:check
    npm audit --audit-level=high
    for ui_script in \
        ui/app.js \
        ui/desktop-diagnostics.js \
        ui/learning-lab.js \
        ui/liaison-station.js \
        ui/memory-bubble-map.js \
        ui/programme.js \
        ui/project-flow.js \
        ui/repository-library.js \
        ui/repository-onboarding.js \
        ui/repository-records.js \
        ui/source-lens-console.js \
        ui/source-map-public-repository.js \
        ui/source-map-tool.js \
        ui/source-map-viewer.js \
        ui/vendor/gitdiagram/source-map-viewer.js
    do
        node --check "$ui_script"
    done
    npm run test:ui
}

run_test_engine() {
    if [[ -z "${ANISGUARD_CI_ARTIFACT_DIR:-}" ]]; then
        echo "test-engine requires an explicit ANISGUARD_CI_ARTIFACT_DIR" >&2
        return 2
    fi
    if [[ -n "${ANISGUARD_EXPERIMENTAL_CORE:-}" ]]; then
        verify_experimental_test_core
    else
        build_experimental_test_core
    fi
}

run_native() (
    require_tool g++
    local build_dir=""
    local native_binary="${ANISGUARD_NATIVE_ARTIFACT_PATH:-}"
    if [[ -n "$native_binary" ]]; then
        if [[ "$native_binary" != /* ]]; then
            native_binary="$ROOT/$native_binary"
        fi
        case "$native_binary" in
            "$ROOT"/release-bundle/*) ;;
            *)
                echo "Refusing native CI artifact outside release-bundle: $native_binary" >&2
                return 2
                ;;
        esac
        case "/$native_binary/" in
            */../*|*/./*)
                echo "Refusing non-canonical native CI artifact path: $native_binary" >&2
                return 2
                ;;
        esac
        if [[ -L "$ROOT/release-bundle" ]]; then
            echo "Refusing symlinked release-bundle for native CI artifact." >&2
            return 2
        fi
        if [[ -e "$native_binary" || -L "$native_binary" ]]; then
            echo "Refusing to overwrite native CI artifact: $native_binary" >&2
            return 1
        fi
        mkdir -p "$(dirname -- "$native_binary")"
    else
        build_dir="$(mktemp -d /tmp/anisguard-ci-native.XXXXXX)"
        native_binary="$build_dir/gem-core"
        trap 'if [[ -n "$build_dir" ]]; then rm -rf -- "$build_dir"; fi' EXIT
    fi
    g++ -std=c++17 -O2 -Wall -Wextra -Wpedantic gem-core.cpp -o "$native_binary"
    local help_output
    help_output="$("$native_binary" 2>&1 || true)"
    grep -q "Commands:" <<<"$help_output"
    bash scripts/linux/test-core.sh
)

run_portable() {
    require_tool find
    require_tool pwsh
    require_tool x86_64-w64-mingw32-g++

    local shell_count=0
    while IFS= read -r -d '' script; do
        bash -n "$script"
        ((shell_count += 1))
    done < <(
        find . \
            \( -type d \( \
                -name .agents -o \
                -name .codex -o \
                -name .git -o \
                -name .venv -o \
                -name .runtime -o \
                -name build -o \
                -name dist -o \
                -name node_modules -o \
                -name release-bundle \
            \) -prune \) -o \
            -type f -name '*.sh' -print0
    )
    echo "Bash syntax passed for $shell_count maintained scripts."

    pwsh -NoProfile -File scripts/check_powershell.ps1
    x86_64-w64-mingw32-g++ \
        -std=c++17 -Wall -Wextra -Wpedantic -fsyntax-only gem-core.cpp
    "$PYTHON" scripts/check_windows_compat.py
    bash tests/test_windows_server.sh
}

run_analysis() (
    require_tool "$PYTHON"
    require_tool find
    require_tool g++
    require_tool shellcheck
    require_tool pwsh

    "$PYTHON" -m mypy --strict \
        agent_launch.py \
        anisguard/core/global_context.py \
        anisguard/core/workflow_profiles.py \
        scripts/audit_codex_session_context.py \
        scripts/check_complexity.py \
        scripts/check_public_artifacts.py \
        scripts/check_release_metadata.py \
        scripts/package_release.py \
        scripts/verify.py

    mkdir -p test-results
    # Shared between workers as in run_python; one worker needs over 90 minutes.
    "$PYTHON" -m pytest -q -n auto --dist loadfile \
        --cov=agent_launch \
        --cov=anisguard.core.global_context \
        --cov=anisguard.core.workflow_profiles \
        --cov=scripts.verify \
        --cov-branch \
        --cov-report=term-missing \
        --cov-report=json:test-results/coverage.json

    local shell_scripts=()
    while IFS= read -r -d '' script; do
        shell_scripts+=("$script")
    done < <(
        find . \
            \( -type d \( \
                -name .agents -o \
                -name .codex -o \
                -name .git -o \
                -name .venv -o \
                -name .runtime -o \
                -name build -o \
                -name dist -o \
                -name node_modules -o \
                -name release-bundle \
            \) -prune \) -o \
            -type f -name '*.sh' -print0
    )
    shellcheck --severity=warning "${shell_scripts[@]}"
    pwsh -NoProfile -File scripts/check_powershell.ps1 -Analyze

    local sanitizer_dir
    sanitizer_dir="$(mktemp -d /tmp/anisguard-ci-sanitizers.XXXXXX)"
    trap 'rm -rf -- "$sanitizer_dir"' EXIT
    g++ \
        -std=c++17 -O1 -g -Wall -Wextra -Wpedantic \
        -fsanitize=address,undefined -fno-omit-frame-pointer \
        tests/test_gem_core.cpp -o "$sanitizer_dir/run_tests"
    ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1 \
        "$sanitizer_dir/run_tests"
)

run_release() {
    require_tool "$PYTHON"
    require_tool tar
    require_tool sha256sum
    local windows_native="${ANISGUARD_WINDOWS_NATIVE_BINARY:-$ROOT/gem-core.exe}"
    local linux_native="${ANISGUARD_LINUX_NATIVE_BINARY:-$ROOT/gem-core}"
    local candidate_dir
    local windows_candidate
    local linux_candidate
    if [[ -n "${ANISGUARD_RELEASE_CANDIDATE_DIR:-}" ]]; then
        candidate_dir="${ANISGUARD_RELEASE_CANDIDATE_DIR}"
        if [[ "$candidate_dir" != /* ]]; then
            candidate_dir="$ROOT/$candidate_dir"
        fi
        candidate_dir="$("$PYTHON" -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve())' "$candidate_dir")"
        case "$candidate_dir" in
            "$ROOT"/release-bundle/*) ;;
            *)
                echo "Refusing release candidates outside release-bundle: $candidate_dir" >&2
                return 2
                ;;
        esac
        mkdir -p "$candidate_dir"
    else
        mkdir -p "$ROOT/release-bundle"
        candidate_dir="$(mktemp -d "$ROOT/release-bundle/verification.XXXXXX")"
    fi
    windows_candidate="$candidate_dir/AnisGuard-Windows-candidate.zip"
    linux_candidate="$candidate_dir/AnisGuard-Linux-candidate.tar.gz"
    "$PYTHON" scripts/package_release.py windows --native-binary "$windows_native" --output "$windows_candidate"
    "$PYTHON" scripts/package_release.py linux --native-binary "$linux_native" --output "$linux_candidate"
    bash tests/test_release_package.sh "$windows_candidate"
    bash tests/test_linux_package.sh "$linux_candidate"
    "$PYTHON" scripts/check_public_artifacts.py \
        "$windows_candidate" "$linux_candidate"
    sha256sum "$windows_candidate"
    sha256sum "$linux_candidate"
    printf 'Release candidates retained at %s\n' "$candidate_dir"
}

case "$GROUP" in
    fast) run_fast ;;
    test-engine) run_test_engine ;;
    python) run_python ;;
    frontend) run_frontend ;;
    native) run_native ;;
    portable) run_portable ;;
    analysis) run_analysis ;;
    release) run_release ;;
    full)
        run_python
        run_frontend
        run_native
        run_portable
        run_analysis
        ;;
    all)
        run_python
        run_frontend
        run_native
        run_portable
        run_analysis
        run_release
        ;;
    *)
        echo "Usage: scripts/ci.sh [fast|test-engine|python|frontend|native|portable|analysis|full|release|all]" >&2
        exit 2
        ;;
esac
