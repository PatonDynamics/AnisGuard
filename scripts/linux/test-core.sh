#!/bin/bash
set -e

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

echo "Building test suite..."
test_build_dir=""
test_binary="${ANISGUARD_CORE_TEST_BINARY:-}"
if [[ -z "$test_binary" ]]; then
    test_build_dir="$(mktemp -d "${TMPDIR:-/tmp}/anisguard-core-tests.XXXXXX")"
    test_binary="$test_build_dir/run_tests"
    trap 'if [[ -n "$test_build_dir" ]]; then rm -rf -- "$test_build_dir"; fi' EXIT
else
    if [[ -e "$test_binary" || -L "$test_binary" ]]; then
        echo "Refusing to overwrite core test binary: $test_binary" >&2
        exit 1
    fi
    mkdir -p "$(dirname -- "$test_binary")"
fi
"${CXX:-g++}" -std=c++17 -O2 -pthread tests/test_gem_core.cpp -o "$test_binary"

echo "Running tests..."
"$test_binary"
