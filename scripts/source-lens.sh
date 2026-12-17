#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
package_root="$repo_root/tools/source-lens"

show_help() {
    cat <<'EOF'
Source Lens - Multi-Language AST Analysis, Code Graph & Binary Decompiler

Usage:
  ./scripts/source-lens.sh [command] [options]

Commands:
  analyze   Bounded AST syntax and structure extraction (JS/TS, Python, C++, Rust).
            Usage: ./scripts/source-lens.sh analyze --workspace ROOT [--path RELATIVE]
            (Default when flags like --workspace are passed directly)

  graph     Hierarchical multi-language code graph and symbol dependency analysis.
            Usage: ./scripts/source-lens.sh graph --workspace ROOT [--path RELATIVE]

  rea       Full REA reverse engineering engine & Ghidra 12.2 headless decompiler.
            Usage: ./scripts/source-lens.sh rea [options]
            Example: ./scripts/source-lens.sh rea mcp (starts stdio MCP server)

  help      Show this help information.

Examples:
  ./scripts/source-lens.sh graph --workspace "$PWD" --path src
  ./scripts/source-lens.sh analyze --workspace "$PWD" --path src/main.ts
  ./scripts/source-lens.sh rea --help
EOF
}

cmd="${1:-}"
if [[ "$cmd" == "help" || "$cmd" == "--help" || "$cmd" == "-h" ]]; then
    show_help
    exit 0
fi

if [[ "$cmd" == "rea" ]]; then
    shift
    exec "$repo_root/scripts/source-lens-rea.sh" "$@"
fi

if ! command -v node >/dev/null 2>&1; then
    printf '%s\n' 'Source Lens requires Node.js ^22.19.0 || >=24.11.0.' >&2
    exit 1
fi
node -e 'const version = process.versions.node; const [major, minor] = version.split(".").map(Number); const supported = /^\d+\.\d+\.\d+$/.test(version) && ((major === 22 && minor >= 19) || major > 24 || (major === 24 && minor >= 11)); if (!supported) { console.error("Source Lens requires Node.js ^22.19.0 || >=24.11.0; found " + version); process.exit(1); }'

if [[ ! -f "$package_root/dist/cli.js" || ! -f "$package_root/dist/graph-cli.js" ]]; then
    printf '%s\n' 'Build Source Lens first: cd tools/source-lens && npm ci --ignore-scripts && npm run build' >&2
    exit 1
fi

if [[ "$cmd" == "graph" ]]; then
    shift
    exec node "$package_root/dist/graph-cli.js" "$@"
fi

if [[ "$cmd" == "analyze" ]]; then
    shift
    exec node "$package_root/dist/cli.js" "$@"
fi

exec node "$package_root/dist/cli.js" "$@"
