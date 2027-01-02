#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ "$(basename "$SCRIPT_DIR")" = "linux" ] && [ "$(basename "$(dirname "$SCRIPT_DIR")")" = "scripts" ] && [ -f "$SCRIPT_DIR/../../server.py" ]; then
  SOURCE_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
else
  SOURCE_DIR="$SCRIPT_DIR"
fi
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
INSTALL_DIR="$DATA_HOME/anisguard"
BACKUP_ROOT="$DATA_HOME/anisguard-upgrade-backups"
HELPER="$SOURCE_DIR/scripts/linux_install_transaction.py"

if [[ "$#" -eq 2 && ( "$1" == "--reverse" || "$1" == "--recover" ) ]]; then
    exec python3 "$HELPER" "${1#--}" --receipt "$2"
fi
if [[ "$#" -ne 0 ]]; then
    echo "Usage: Setup-AnisGuard.sh [--reverse|--recover exact-install-receipt.json]" >&2
    exit 2
fi
exec python3 "$HELPER" install --source "$SOURCE_DIR" \
    --install "$INSTALL_DIR" --backups "$BACKUP_ROOT"
