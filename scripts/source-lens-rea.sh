#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
engine_root="$repo_root/tools/source-lens/engines/rea"
dispatcher="$engine_root/node_modules/rea-agents/scripts/rea.mjs"

if ! command -v node >/dev/null 2>&1; then
    printf '%s\n' 'The REA engine requires Node.js ^22.23.4 || ^24.22.1 || >=26.12.1.' >&2
    exit 1
fi
if [[ ! -f "$dispatcher" ]]; then
    printf '%s\n' 'Install the pinned REA engine first: cd tools/source-lens/engines/rea && npm ci --ignore-scripts --omit=optional --no-audit --no-fund' >&2
    exit 1
fi

node - "$engine_root" <<'JS'
const fs = require("node:fs");
const path = require("node:path");
const version = process.versions.node;
const [major, minor, patch] = version.split(".").map(Number);
if (!/^\d+\.\d+\.\d+$/.test(version) || !(
    (major === 22 && (minor > 23 || (minor === 23 && patch >= 4))) ||
    (major === 24 && (minor > 22 || (minor === 22 && patch >= 1))) ||
    (major > 26 || (major === 26 && (minor > 12 || (minor === 12 && patch >= 1))))
)) {
    console.error("REA requires Node.js ^22.23.4 || ^24.22.1 || >=26.12.1; found " + version);
    process.exit(1);
}
const root = process.argv[2];
const expected = JSON.parse(fs.readFileSync(path.join(root, "package.json"), "utf8")).dependencies["rea-agents"];
const actual = JSON.parse(fs.readFileSync(path.join(root, "node_modules/rea-agents/package.json"), "utf8")).version;
if (actual !== expected) {
    console.error("REA runtime differs from its pinned version; run the documented npm ci command.");
    process.exit(1);
}
JS

# Keep upstream scratch local and suppress its interactive npm update checks.
umask 077
runtime_tmp="$engine_root/.runtime/tmp"
if [[ -n "${SOURCE_LENS_REA_TMPDIR:-}" ]]; then
    runtime_tmp="$SOURCE_LENS_REA_TMPDIR"
    if [[ ! "$runtime_tmp" =~ ^/tmp/ag-sl-[a-z0-9_]{8}$ || ! -d "$runtime_tmp" ||
          -L "$runtime_tmp" || ! -O "$runtime_tmp" ||
          "$(realpath -- "$runtime_tmp")" != "$runtime_tmp" ||
          "$(stat -c %a -- "$runtime_tmp")" != 700 ]]; then
        printf '%s\n' 'Source Lens requires an owned, canonical, private workbench temporary directory.' >&2
        exit 1
    fi
else
    mkdir -p -- "$runtime_tmp"
fi
export TMPDIR="$runtime_tmp"
export NO_UPDATE_NOTIFIER=1

# Prefer the separately verified local native tools when the owner has not
# selected an external installation. Neither setting changes the login shell.
if [[ -z "${GHIDRA_INSTALL_DIR:-}" && -x "$engine_root/.runtime/ghidra_12.2_PUBLIC/support/analyzeHeadless" ]]; then
    export GHIDRA_INSTALL_DIR="$engine_root/.runtime/ghidra_12.2_PUBLIC"
fi
if [[ -z "${JAVA_HOME:-}" && -x "$engine_root/.runtime/jdk-25/bin/javac" ]]; then
    export JAVA_HOME="$engine_root/.runtime/jdk-25"
fi
export GHIDRA_HEADLESS_MAXMEM="${GHIDRA_HEADLESS_MAXMEM:-1G}"

if [[ $# -eq 0 ]]; then
    set -- --help
fi
exec node "$dispatcher" "$@"
