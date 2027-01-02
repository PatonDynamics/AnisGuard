#!/bin/bash
# AnisGuard · Workspace Shield Pro — smart single-window launcher.
#
# Modes:
#   -a / --app       Force native pywebview app window
#   -b / --browser   Force system browser tab
#   (no flag)        AUTO — scan the machine state and pick exactly ONE window:
#                      1. Visible app already running?      → reuse it, open nothing new.
#                      2. Headless server already running?  → attach one visible window.
#                      3. pywebview importable?             → app mode (server.py owns the window)
#                      4. otherwise                         → browser mode (server.py owns the tab)
#
# CRITICAL: this launcher NEVER opens a browser itself while also starting
# server.py in app mode — server.py opens its own window/tab exactly once.
# That is the fix for the historical "double open" regression.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ "$(basename "$SCRIPT_DIR")" = "linux" ] && [ "$(basename "$(dirname "$SCRIPT_DIR")")" = "scripts" ] && [ -f "$SCRIPT_DIR/../../server.py" ]; then
  DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
else
  DIR="$SCRIPT_DIR"
fi
cd "$DIR" || exit 1
PORT=8488
STATE_DIR="${ANISGUARD_STATE_DIR:-${ANISGUARD_USER_HOME:-$HOME}/.anisguard}"

# Prefer the project virtualenv (has pywebview installed); fall back to system python3.
PYTHON="${ANISGUARD_PYTHON:-}"
if [ -z "$PYTHON" ]; then
  PYTHON="python3"
  for candidate in "$DIR/.venv/bin/python" "$DIR/../.venv/bin/python"; do
    if [ -x "$candidate" ]; then
      PYTHON="$candidate"
      break
    fi
  done
fi

MODE="auto"
case "${1:-}" in
  -a|--app)     MODE="app" ;;
  -b|--browser) MODE="browser" ;;
esac

# --- PC state scan -----------------------------------------------------------
backend_state() {
  "$PYTHON" "$DIR/anisguard/platform/launch_readiness.py" --port "$PORT" --root "$DIR" \
    --prepare --state-dir "$STATE_DIR"
}

pywebview_available() {
  "$PYTHON" - <<'EOF' > /dev/null 2>&1
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
import webview
EOF
}

visible_window_state() {
  "$PYTHON" "$DIR/anisguard/platform/launch_readiness.py" --port "$PORT" --root "$DIR" \
    --window-state --state-dir "$STATE_DIR"
}

open_browser() {
  xdg-open "http://127.0.0.1:$PORT" >/dev/null 2>&1 &
}

backend_state
READINESS=$?
if [ "$READINESS" -ne 0 ] && [ "$READINESS" -ne 3 ]; then
  echo " [ERROR] Port $PORT has an unknown or stale backend that cannot be safely restarted; launch refused. Close the existing AnisGuard app and try again." >&2
  exit 1
fi

if [ "$READINESS" -eq 0 ]; then
  echo " [*] AnisGuard backend already running on port $PORT."
  if [ "$MODE" = "browser" ]; then
    open_browser
    exit 0
  fi
  visible_window_state
  WINDOW_STATE=$?
  if [ "$WINDOW_STATE" -eq 0 ]; then
    echo " [*] AnisGuard window is already open — reusing existing instance."
    exit 0
  fi
  if [ "$WINDOW_STATE" -ne 3 ]; then
    echo " [ERROR] A live app owner could not be verified; no additional window was started." >&2
    exit 1
  fi
  if pywebview_available; then
    echo " [*] Attaching a native window to the existing backend."
    exec "$PYTHON" "$DIR/server.py" --app --reuse-server
  fi
  echo " [*] Native window unavailable — opening the existing backend in a browser."
  open_browser
  exit 0
fi

if [ "$MODE" = "auto" ]; then
  if pywebview_available; then
    MODE="app"
  else
    MODE="browser"
  fi
  echo " [*] AUTO mode selected: $MODE"
fi

# server.py owns window/tab creation in BOTH modes (exactly one open).
if [ "$MODE" = "app" ]; then
  exec "$PYTHON" "$DIR/server.py" --app
else
  exec "$PYTHON" "$DIR/server.py" --browser
fi
