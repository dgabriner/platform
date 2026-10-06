#!/usr/bin/env bash
# Quick start -> start -> stop check for make demo. Uses 5063 and a temp DEMO_DIR.
# After the first start, asserts the morning demo seeds (watchlist, unread, BLS CPI).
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

echo "demo_restart_check: assert morning demo seeds in $DEMO_DB"
DATABASE_URL="sqlite:///${DEMO_DB}" "$VENV/python" - <<'PY'
import os
import sys
from platform_app import create_app
from platform_app.core.extensions import db
from platform_app.core.models import Notification, Observation, Series, Watchlist

app = create_app("development")
with app.app_context():
    n_wl = db.session.execute(db.select(db.func.count()).select_from(Watchlist)).scalar()
    n_unread = db.session.execute(
        db.select(db.func.count()).select_from(Notification).where(Notification.read_at.is_(None))
    ).scalar()
    bls = db.session.execute(
        db.select(Series).filter_by(source="bls", external_id="CUUR0000SA0")).scalar()
    n_obs = 0
    if bls is not None:
        n_obs = db.session.execute(
            db.select(db.func.count()).select_from(Observation).where(Observation.series_id == bls.id)
        ).scalar()
    problems = []
    if not n_wl:
        problems.append("watchlists==0")
    if not n_unread:
        problems.append("unread_notifications==0")
    if bls is None:
        problems.append("missing bls:CUUR0000SA0")
    elif not n_obs:
        problems.append("bls:CUUR0000SA0 has no observations")
    if problems:
        print("demo_restart_check: FAIL seed asserts:", "; ".join(problems), file=sys.stderr)
        sys.exit(1)
    print(f"demo_restart_check: seeds ok watchlists={n_wl} unread={n_unread} "
          f"bls_cpi_observations={n_obs}")
PY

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
