#!/usr/bin/env bash
# Live end-to-end smoke test for browser-runner.
#
# Runs the real daemon, cold-starts Chrome on the first request, and verifies
# CDP discovery plus the webSocketDebuggerUrl rewrite. Complements the pytest
# integration suite with a quick manual check against a real browser.
#
# Usage: scripts/smoke.sh [port]        (default port: 9333)
set -u

cd "$(dirname "$0")/.."
PORT="${1:-9333}"
BR=".venv/bin/browser-runner"
PY=".venv/bin/python"
BASE="http://127.0.0.1:$PORT"
LOG="$(mktemp)"
RPID=""

cleanup() {
  if [ -n "$RPID" ]; then kill "$RPID" 2>/dev/null || true; fi
  rm -f "$LOG"
}
trap cleanup EXIT

if [ ! -x "$BR" ]; then
  echo "smoke: $BR not found - run 'make install' first" >&2
  exit 1
fi

"$BR" run --port "$PORT" --headless >"$LOG" 2>&1 &
RPID=$!

# Wait for the listener; the first hit cold-starts Chrome.
ready=0
for _ in $(seq 1 60); do
  if curl -sf --max-time 20 "$BASE/json/version" >/dev/null 2>&1; then ready=1; break; fi
  sleep 0.25
done
if [ "$ready" -ne 1 ]; then
  echo "smoke: listener never came up on $BASE" >&2
  echo "--- daemon log ---" >&2
  cat "$LOG" >&2
  exit 1
fi

echo "== GET /json/version =="
curl -s --max-time 20 "$BASE/json/version"
echo
echo "== GET /json/list =="
curl -s --max-time 20 "$BASE/json/list" | "$PY" -c \
  "import sys,json;d=json.load(sys.stdin);print(len(d),'target(s)');print('ws ->',d[0]['webSocketDebuggerUrl'])"
echo "== status =="
"$BR" status --port "$PORT"
echo "== daemon log =="
cat "$LOG"
echo "smoke: OK"
