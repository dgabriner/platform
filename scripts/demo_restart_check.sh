#!/usr/bin/env bash
# Quick start -> start -> stop check for make demo. Uses 5063 and a temp DEMO_DIR.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export DEMO_DIR="${DEMO_DIR:-/tmp/demo-restart-check-$$}"
export DEMO_DB="$DEMO_DIR/demo.db"
export DEMO_PORT="${DEMO_PORT:-5063}"
export VENV="${VENV:-/workspace/hello-db/.venv/bin}"
mkdir -p "$DEMO_DIR"
cleanup() { "$ROOT/scripts/demo.sh" stop >/dev/null 2>&1 || true; rm -rf "$DEMO_DIR"; }
trap cleanup EXIT

echo "demo_restart_check: first start on :$DEMO_PORT"
"$ROOT/scripts/demo.sh" start
curl -sf "http://127.0.0.1:${DEMO_PORT}/health" >/dev/null

echo "demo_restart_check: second start (restart) on :$DEMO_PORT"
"$ROOT/scripts/demo.sh" start
curl -sf "http://127.0.0.1:${DEMO_PORT}/health" >/dev/null

echo "demo_restart_check: stop"
"$ROOT/scripts/demo.sh" stop
if curl -sf "http://127.0.0.1:${DEMO_PORT}/health" >/dev/null 2>&1; then
  echo "demo_restart_check: FAIL still listening after stop" >&2
  exit 1
fi
echo "demo_restart_check: ok"
