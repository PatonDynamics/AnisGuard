#!/bin/bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEST_ROOT="$(mktemp -d)"
OWNER_PID=""
cleanup() {
  if [ -n "$OWNER_PID" ]; then kill "$OWNER_PID" 2>/dev/null || true; fi
  rm -rf "$TEST_ROOT"
}
trap cleanup EXIT

MOCK_BIN="$TEST_ROOT/bin"
mkdir -p "$MOCK_BIN" "$TEST_ROOT/state"

printf '%s\n' \
  '#!/bin/sh' \
  'printf "%s\\n" "$*" > "$ANISGUARD_BROWSER_LOG"' \
  > "$MOCK_BIN/xdg-open"
chmod +x "$MOCK_BIN/xdg-open"

FAKE_PYTHON="$MOCK_BIN/python"
printf '%s\n' \
  '#!/bin/sh' \
  'case "${1:-}" in */launch_readiness.py) case "$*" in *--window-state*) exit "${ANISGUARD_TEST_WINDOW_STATE:-3}" ;; esac; exit "${ANISGUARD_TEST_READINESS:-0}" ;; esac' \
  'if [ "${1:-}" = "-" ]; then [ "${ANISGUARD_TEST_WEBVIEW:-1}" = "1" ]; exit; fi' \
  'if [ "${ANISGUARD_TEST_HOLD:-}" = "1" ]; then sleep 30; exit 0; fi' \
  'printf "%s\\n" "$*" > "$ANISGUARD_TEST_LOG"' \
  > "$FAKE_PYTHON"
chmod +x "$FAKE_PYTHON"

ANISGUARD_TEST_LOG="$TEST_ROOT/launch.log" \
ANISGUARD_STATE_DIR="$TEST_ROOT/state" \
ANISGUARD_PYTHON="$FAKE_PYTHON" \
PATH="$MOCK_BIN:$PATH" \
  "$ROOT/scripts/linux/Workspace-Shield-Pro.sh"

EXPECTED="$ROOT/server.py --app --reuse-server"
ACTUAL="$(cat "$TEST_ROOT/launch.log")"
[ "$ACTUAL" = "$EXPECTED" ] || {
  echo "Expected launcher args: $EXPECTED" >&2
  echo "Actual launcher args:   $ACTUAL" >&2
  exit 1
}

rm -f "$TEST_ROOT/launch.log"
ANISGUARD_TEST_HOLD=1 "$FAKE_PYTHON" "$ROOT/server.py" --app &
OWNER_PID=$!
printf '%s' "$OWNER_PID" > "$TEST_ROOT/state/server.lock"
sleep 0.1

ANISGUARD_TEST_LOG="$TEST_ROOT/launch.log" \
ANISGUARD_TEST_WINDOW_STATE=0 \
ANISGUARD_STATE_DIR="$TEST_ROOT/state" \
ANISGUARD_PYTHON="$FAKE_PYTHON" \
PATH="$MOCK_BIN:$PATH" \
  "$ROOT/scripts/linux/Workspace-Shield-Pro.sh"

[ ! -e "$TEST_ROOT/launch.log" ] || {
  echo "Launcher started a duplicate app despite a live native owner." >&2
  exit 1
}

kill "$OWNER_PID"
wait "$OWNER_PID" 2>/dev/null || true
OWNER_PID=""
rm -f "$TEST_ROOT/state/server.lock"

ANISGUARD_TEST_WEBVIEW=0 \
ANISGUARD_BROWSER_LOG="$TEST_ROOT/browser.log" \
ANISGUARD_STATE_DIR="$TEST_ROOT/state" \
ANISGUARD_PYTHON="$FAKE_PYTHON" \
PATH="$MOCK_BIN:$PATH" \
  "$ROOT/scripts/linux/Workspace-Shield-Pro.sh"

for _attempt in 1 2 3 4 5; do
  [ -e "$TEST_ROOT/browser.log" ] && break
  sleep 0.1
done
[ "$(cat "$TEST_ROOT/browser.log")" = "http://127.0.0.1:8488" ] || {
  echo "Launcher did not open the live backend in the browser fallback." >&2
  exit 1
}

# Unknown live window ownership also refuses a second native window.
rm -f "$TEST_ROOT/launch.log"
if ANISGUARD_TEST_WINDOW_STATE=4 \
   ANISGUARD_TEST_LOG="$TEST_ROOT/launch.log" \
   ANISGUARD_STATE_DIR="$TEST_ROOT/state" \
   ANISGUARD_PYTHON="$FAKE_PYTHON" \
   PATH="$MOCK_BIN:$PATH" \
     "$ROOT/scripts/linux/Workspace-Shield-Pro.sh"; then
  echo "Unverified window owner unexpectedly accepted" >&2
  exit 1
fi
[ ! -e "$TEST_ROOT/launch.log" ]

# Absence permits one fresh backend; occupied/unverified refuses all opens.
rm -f "$TEST_ROOT/launch.log" "$TEST_ROOT/browser.log"
ANISGUARD_TEST_READINESS=3 \
ANISGUARD_TEST_LOG="$TEST_ROOT/launch.log" \
ANISGUARD_STATE_DIR="$TEST_ROOT/state" \
ANISGUARD_PYTHON="$FAKE_PYTHON" \
PATH="$MOCK_BIN:$PATH" \
  "$ROOT/scripts/linux/Workspace-Shield-Pro.sh" --app
[ "$(cat "$TEST_ROOT/launch.log")" = "$ROOT/server.py --app" ]
rm -f "$TEST_ROOT/launch.log"
for probe_status in 4 5 1 127; do
  if ANISGUARD_TEST_READINESS="$probe_status" \
     ANISGUARD_TEST_LOG="$TEST_ROOT/launch.log" \
     ANISGUARD_BROWSER_LOG="$TEST_ROOT/browser.log" \
     ANISGUARD_STATE_DIR="$TEST_ROOT/state" \
     ANISGUARD_PYTHON="$FAKE_PYTHON" \
     PATH="$MOCK_BIN:$PATH" \
       "$ROOT/scripts/linux/Workspace-Shield-Pro.sh" --browser; then
    echo "Unverified probe unexpectedly accepted" >&2
    exit 1
  fi
  [ ! -e "$TEST_ROOT/launch.log" ] && [ ! -e "$TEST_ROOT/browser.log" ]
done

echo "Linux launcher absence and occupied/unverified refusal: PASS"
echo "Linux launcher live-backend adoption: PASS"
echo "Linux launcher single-window reuse: PASS"
echo "Linux launcher browser fallback: PASS"
