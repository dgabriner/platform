#!/usr/bin/env bash
# Click-around demo on a throwaway DB.
# Usage: demo.sh [start|restart|stop|status|help]
#   start/restart  stop our pidfile server, refuse if anything else holds the port, reseed, start
#   stop           kill only the pidfile gunicorn
#   status         read-only: pid, port listeners, HTTP health. Never touches the DB or processes.
# Unknown commands print usage and exit 2 (they never restart).
# Never touches hello.db or ports below 5056.
# Stop only kills the pid in the demo pidfile (never a teammate's listener).
# Reserved shared-box ports (5055, 5057-5060) are refused; 5056 is the demo default.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENV="${VENV:-/workspace/hello-db/.venv/bin}"
DEMO_DIR="${DEMO_DIR:-/workspace/demo-data}"
DEMO_DB="${DEMO_DB:-$DEMO_DIR/demo.db}"
DEMO_PORT="${DEMO_PORT:-5056}"
DEMO_BIND="${DEMO_BIND:-127.0.0.1:${DEMO_PORT}}"
DEMO_EMAIL="${DEMO_EMAIL:-demo@hello-db.local}"
ACTION="${1:-start}"

refuse() { echo "demo: $*" >&2; exit 1; }
usage() { echo "usage: demo.sh [start|restart|stop|status|help]" >&2; }

case "$ACTION" in
  start | restart | stop | status) ;;
  help | -h | --help) usage; exit 0 ;;
  *) echo "demo: unknown command '$ACTION'" >&2; usage; exit 2 ;;
esac

# Port must be an integer >= 5056 (never 5055). Reserved teammate ports are refused.
# 5056 is the make-demo default; 5055/5057-5060 are shared long-running servers.
RESERVED_PORTS="5055 5057 5058 5059 5060"
if ! [[ "$DEMO_PORT" =~ ^[0-9]+$ ]] || [ "$DEMO_PORT" -lt 5056 ]; then
  refuse "refusing DEMO_PORT=$DEMO_PORT (use an integer port >= 5056)"
fi
for reserved in $RESERVED_PORTS; do
  if [ "$DEMO_PORT" = "$reserved" ]; then
    refuse "refusing DEMO_PORT=$DEMO_PORT (reserved on this box; use 5056 or 5061+)"
  fi
done

# Resolve and validate DEMO_DB is under DEMO_DIR.
_paths="$(
  DEMO_DIR="$DEMO_DIR" DEMO_DB="$DEMO_DB" ROOT="$ROOT" python3 -c '
import os, sys
from pathlib import Path
demo_dir = Path(os.environ["DEMO_DIR"]).expanduser().resolve()
raw = Path(os.environ["DEMO_DB"]).expanduser()
demo_db = (raw if raw.is_absolute() else demo_dir / raw).resolve()
root_hello = (Path(os.environ["ROOT"]) / "hello.db").resolve()
try:
    demo_db.relative_to(demo_dir)
except ValueError:
    sys.stderr.write("DEMO_DB must be under DEMO_DIR\n")
    sys.exit(2)
if demo_db == root_hello or demo_db.name == "hello.db":
    sys.stderr.write("hello.db is not allowed\n")
    sys.exit(2)
print(demo_dir)
print(demo_db)
')" || refuse "invalid DEMO_DB (must be under DEMO_DIR, not hello.db)"
DEMO_DIR="$(printf '%s\n' "$_paths" | sed -n '1p')"
DEMO_DB="$(printf '%s\n' "$_paths" | sed -n '2p')"
DEMO_PASS_FILE="${DEMO_PASS_FILE:-$DEMO_DIR/demo.password}"
DEMO_PID="${DEMO_PID:-$DEMO_DIR/demo.pid}"
DEMO_LOG="${DEMO_LOG:-$DEMO_DIR/demo.log}"
DEMO_BIND="127.0.0.1:${DEMO_PORT}"

is_gunicorn_pid() {
  # True only if /proc/$1/cmdline looks like our gunicorn master (guards against pid reuse).
  local pid="$1"
  [ -n "$pid" ] || return 1
  [ -r "/proc/$pid/cmdline" ] || return 1
  tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null | grep -q '[g]unicorn'
}

port_listener_pids() {
  # Pids listening on DEMO_PORT (ss first, fuser fallback). Prints "?" if a listener has no visible pid.
  local out
  out="$(ss -ltnpH "sport = :$DEMO_PORT" 2>/dev/null || true)"
  if [ -n "$out" ]; then
    local pids
    pids="$(printf '%s\n' "$out" | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u | tr '\n' ' ')"
    if [ -n "$pids" ]; then echo "$pids"; else echo "?"; fi
    return 0
  fi
  if command -v fuser >/dev/null 2>&1; then
    { fuser -n tcp "$DEMO_PORT" 2>/dev/null || true; } | tr -s ' ' | sed 's/^ //'
  fi
}

port_in_use_by_other() {
  # True if something listens on DEMO_PORT and it is not our pidfile process or its children.
  # Gunicorn workers hold the socket under their own pids, so children of the master count as ours.
  our=""
  if [ -f "$DEMO_PID" ]; then
    our="$(cat "$DEMO_PID" 2>/dev/null || true)"
  fi
  # Capture first, then feed via here-string: piping ss into python let python exit early,
  # ss got SIGPIPE, and pipefail turned "in use" into "free" (intermittent reseed under a live server).
  local listing
  listing="$(ss -ltnp 2>/dev/null || true)"
  DEMO_PORT="$DEMO_PORT" OUR_PID="$our" python3 -c '
import os, re, sys

port = os.environ["DEMO_PORT"]
our = (os.environ.get("OUR_PID") or "").strip()

def is_ours(pid: str) -> bool:
    if not our:
        return False
    if pid == our:
        return True
    # Walk parents up to the pidfile master (covers gunicorn workers).
    cur = pid
    seen = set()
    while cur and cur not in seen:
        seen.add(cur)
        if cur == our:
            return True
        try:
            with open(f"/proc/{cur}/stat") as fh:
                # comm can contain spaces in parentheses; ppid is the field after the closing ")".
                body = fh.read()
            rparen = body.rfind(")")
            if rparen < 0:
                break
            fields = body[rparen + 2 :].split()
            cur = fields[1] if len(fields) > 1 else ""
        except OSError:
            break
    return False

for line in sys.stdin.read().splitlines():
    parts = line.split()
    if len(parts) < 4:
        continue
    local = parts[3]
    if local.startswith("["):
        local_port = local.rsplit("]:", 1)[-1]
    else:
        local_port = local.rsplit(":", 1)[-1]
    if local_port != port:
        continue
    if "users:" not in line:
        # Listener with no visible pid (other user or missing perms): treat as foreign.
        sys.exit(0)
    for pid in re.findall(r"pid=(\d+)", line):
        if not is_ours(pid):
            sys.exit(0)
sys.exit(1)
' <<<"$listing"
}

stop_demo() {
  # Only kill the gunicorn we started (pidfile). Never sweep the port.
  if [ -f "$DEMO_PID" ]; then
    pid="$(cat "$DEMO_PID" || true)"
    if [ -n "${pid:-}" ] && kill -0 "$pid" 2>/dev/null; then
      if is_gunicorn_pid "$pid"; then
        kill "$pid" 2>/dev/null || true
        for _ in 1 2 3 4 5 6 7 8 9 10; do
          kill -0 "$pid" 2>/dev/null || break
          sleep 0.2
        done
        if kill -0 "$pid" 2>/dev/null && is_gunicorn_pid "$pid"; then
          kill -9 "$pid" 2>/dev/null || true
        fi
      else
        echo "demo: pidfile $pid is not gunicorn; leaving it alone" >&2
      fi
    fi
    rm -f "$DEMO_PID"
  fi
}

status_demo() {
  # Read-only. No mkdir, no rm, no kill, no DB access.
  local pid="" alive="no" listeners health="down" code
  if [ -f "$DEMO_PID" ]; then
    pid="$(cat "$DEMO_PID" 2>/dev/null || true)"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then alive="yes"; fi
  fi
  listeners="$(port_listener_pids)"
  code="$(curl -s -o /dev/null -m 3 -w '%{http_code}' "http://${DEMO_BIND}/health" 2>/dev/null || true)"
  [ "$code" = "200" ] && health="ok"
  echo "demo status"
  echo "  pidfile:   ${DEMO_PID} (pid=${pid:-none}, alive=${alive})"
  echo "  port:      ${DEMO_PORT} (listener pids: ${listeners:-none})"
  echo "  health:    ${health} (http ${code:-000})"
  if [ -n "$listeners" ] && [ "$alive" != "yes" ]; then
    echo "  warning:   port ${DEMO_PORT} is held by a process not in the pidfile"
  fi
  [ "$health" = "ok" ]
}

if [ "$ACTION" = "status" ]; then
  status_demo
  exit $?
fi

if [ "$ACTION" = "stop" ]; then
  stop_demo
  echo "demo: stopped"
  exit 0
fi

mkdir -p "$DEMO_DIR"
# Stop our previous run first so a restart does not see our own worker as a stranger.
stop_demo
if port_in_use_by_other; then
  refuse "DEMO_PORT=$DEMO_PORT is already in use by pid(s) $(port_listener_pids) not in $DEMO_PID (maybe a demo whose pidfile was lost). Refusing to kill it or reseed under it; stop that pid by hand first."
fi
# Belt and braces: never delete a DB some process still has open.
if [ -e "$DEMO_DB" ] && command -v fuser >/dev/null 2>&1 && fuser "$DEMO_DB" >/dev/null 2>&1; then
  refuse "$DEMO_DB is still open by pid(s) $(fuser "$DEMO_DB" 2>/dev/null); refusing to reseed under a live server"
fi

# Fresh throwaway DB under DEMO_DIR only (path already validated).
rm -f "$DEMO_DB" "${DEMO_DB}-journal"

# Random password per run; keep it out of the committed tree and out of handbook captures.
if [ -z "${DEMO_PASSWORD:-}" ]; then
  DEMO_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')"
fi
umask 077
printf '%s\n' "$DEMO_PASSWORD" > "$DEMO_PASS_FILE"
chmod 600 "$DEMO_PASS_FILE"

export APP_ENV=development
export SECRET_KEY="${SECRET_KEY:-demo-only-insecure-secret}"
export DATABASE_URL="sqlite:///${DEMO_DB}"
export DEV_OWNER_EMAIL="$DEMO_EMAIL"
export DEV_OWNER_PASSWORD="$DEMO_PASSWORD"
export SCHEDULER_ENABLED=false
export LOG_JSON=true
unset ENV_FILE

cd "$ROOT"
"$VENV/flask" --app wsgi db upgrade
# Seed without echoing the password (flask seed prints email/password).
"$VENV/flask" --app wsgi seed >/dev/null

# Ensure P2.5 fake series + every enabled app's seed rows (idempotent), then demo extras.
DATABASE_URL="$DATABASE_URL" "$VENV/python" - <<'PY'
from platform_app import create_app
from platform_app.core import registry
from platform_app.core.data.bls_demo_seed import ensure_bls_cpi_demo
from platform_app.core.data.fake_seed import ensure_fake_series
from platform_app.core.extensions import db
from platform_app.core.workspaces import ensure_default_workspace
from platform_app.apps.demo.models.greeting import Greeting
from platform_app.apps.demo.models.product import Product

app = create_app("development")
with app.app_context():
    # Same path as `flask seed` for non-production charts and the five app shells.
    ensure_fake_series(commit=False)
    ensure_bls_cpi_demo(commit=False)
    for pkg in registry.app_packages(registry.enabled_names()):
        if hasattr(pkg, "seed"):
            pkg.seed()
    from platform_app.apps.projects.demo_os import seed_os_demo
    seed_os_demo()
    ws = ensure_default_workspace()
    if db.session.execute(db.select(Greeting).filter_by(name="Danny")).scalar() is None:
        db.session.add(Greeting(
            name="Danny",
            message="Fresh bread from the demo",
            workspace_id=ws.id,
        ))
    if db.session.execute(db.select(Product).filter_by(name="Demo Sourdough")).scalar() is None:
        db.session.add(Product(
            name="Demo Sourdough",
            description="Sample loaf for the click-around demo",
            price=8.0,
            in_stock=True,
            workspace_id=ws.id,
        ))
    # Re-link BLS CPI onto the example watchlist if flask seed already created it.
    from platform_app.core.alerts.seed import seed_demo
    seed_demo(ws)
    db.session.commit()

    # Sanity counts so an empty demo fails loudly before gunicorn starts.
    from platform_app.apps.commodities.models.commodity import Commodity
    from platform_app.apps.portfolio.models.holding import Holding
    from platform_app.apps.portfolio.models.transaction import Transaction
    from platform_app.apps.realestate.models.property import Property
    from platform_app.apps.meals.models.recipe import Recipe
    from platform_app.apps.projects.models.project import Project
    from platform_app.core.models import Notification, Observation, Series, Watchlist
    counts = {
        "commodities": db.session.execute(db.select(db.func.count()).select_from(Commodity)).scalar(),
        "holdings": db.session.execute(db.select(db.func.count()).select_from(Holding)).scalar(),
        "portfolio_transactions": db.session.execute(
            db.select(db.func.count()).select_from(Transaction)).scalar(),
        "properties": db.session.execute(db.select(db.func.count()).select_from(Property)).scalar(),
        "recipes": db.session.execute(db.select(db.func.count()).select_from(Recipe)).scalar(),
        "projects": db.session.execute(db.select(db.func.count()).select_from(Project)).scalar(),
        "watchlists": db.session.execute(db.select(db.func.count()).select_from(Watchlist)).scalar(),
        "unread_notifications": db.session.execute(
            db.select(db.func.count()).select_from(Notification).where(Notification.read_at.is_(None))
        ).scalar(),
    }
    missing = [k for k, n in counts.items() if not n]
    if missing:
        raise SystemExit(f"demo seed left empty apps: {missing} (counts={counts})")
    bls = db.session.execute(
        db.select(Series).filter_by(source="bls", external_id="CUUR0000SA0")).scalar()
    if bls is None:
        raise SystemExit("demo seed missing BLS CPI series CUUR0000SA0")
    n_obs = db.session.execute(
        db.select(db.func.count()).select_from(Observation).where(Observation.series_id == bls.id)
    ).scalar()
    if not n_obs:
        raise SystemExit(f"demo seed BLS CPI series {bls.id} has no observations")
    counts["bls_cpi_observations"] = n_obs
    print("demo seed ok:", counts)
PY

export GUNICORN_BIND="$DEMO_BIND"
export GUNICORN_WORKERS=1
export GUNICORN_THREADS=2
: >"$DEMO_LOG"
nohup "$VENV/gunicorn" -c gunicorn.conf.py wsgi:app >>"$DEMO_LOG" 2>&1 &
echo $! >"$DEMO_PID"

ready=0
for _ in $(seq 1 40); do
  if curl -sf "http://${DEMO_BIND}/health" >/dev/null 2>&1; then
    ready=1
    break
  fi
  if ! kill -0 "$(cat "$DEMO_PID")" 2>/dev/null; then
    refuse "gunicorn exited before ready; see $DEMO_LOG"
  fi
  sleep 0.25
done
if [ "$ready" != 1 ]; then
  refuse "timed out waiting for http://${DEMO_BIND}/health; see $DEMO_LOG"
fi

echo "Demo ready (throwaway DB under ${DEMO_DIR}; reserved ports refused; stop is pidfile-only)."
echo "  URL:      http://${DEMO_BIND}/"
echo "  Login:    ${DEMO_EMAIL}"
echo "  Password: see ${DEMO_PASS_FILE} (mode 600; not printed)"
echo "  DB:       ${DEMO_DB}"
echo "  Stop:     make demo-stop"
