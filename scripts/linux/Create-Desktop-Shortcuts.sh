#!/bin/bash
# Creates an AnisGuard launcher in the applications menu and on the
# Desktop (Linux freedesktop.org standard). Run with -r to remove.

REMOVE=false
while getopts "r" opt; do
  case $opt in
    r) REMOVE=true ;;
    *) echo "Usage: $0 [-r]" && exit 1 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ "$(basename "$SCRIPT_DIR")" = "linux" ] && [ "$(basename "$(dirname "$SCRIPT_DIR")")" = "scripts" ] && [ -f "$SCRIPT_DIR/../../server.py" ]; then
  APP_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
else
  APP_ROOT="$SCRIPT_DIR"
fi
APPS_DIR="$HOME/.local/share/applications"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
ENTRY_NAME="anisguard.desktop"

if [ "$REMOVE" = true ]; then
  rm -f "$APPS_DIR/$ENTRY_NAME" "$DESKTOP_DIR/$ENTRY_NAME"
  echo "[LAUNCHERS] AnisGuard desktop entries removed."
  exit 0
fi

mkdir -p "$APPS_DIR"

ICON_LINE=""
if [ -f "$APP_ROOT/ui/logo.png" ]; then
  ICON_LINE="Icon=$APP_ROOT/ui/logo.png"
fi

cat > "$APPS_DIR/$ENTRY_NAME" <<EOF
[Desktop Entry]
Type=Application
Name=AnisGuard
Comment=Workspace Shield - token-saving desktop app
Exec=$SCRIPT_DIR/Workspace-Shield-Pro.sh
Path=$APP_ROOT
Terminal=false
Categories=Development;Utility;
$ICON_LINE
EOF
chmod +x "$APPS_DIR/$ENTRY_NAME"

if [ -d "$DESKTOP_DIR" ]; then
  cp "$APPS_DIR/$ENTRY_NAME" "$DESKTOP_DIR/$ENTRY_NAME"
  chmod +x "$DESKTOP_DIR/$ENTRY_NAME"
  # Mark as trusted on GNOME so it's clickable without a warning
  command -v gio >/dev/null && gio set "$DESKTOP_DIR/$ENTRY_NAME" metadata::trusted true 2>/dev/null
fi

command -v update-desktop-database >/dev/null && update-desktop-database "$APPS_DIR" 2>/dev/null

echo "[LAUNCHERS] Created: AnisGuard (applications menu + Desktop)."
