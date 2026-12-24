#!/usr/bin/env bash
# Put the box back the way make check and scripts/strict_run.sh expect it, after a reboot or reset
# wipes local installs. Idempotent: every step checks first and only changes what is missing.
#
# Usage: scripts/box_restore.sh [--dry-run]
#
# Steps (from README "Postgres profile", .env.postgres.example and conftest.py):
#   1. apt packages: postgresql-$PG_VERSION, postgresql-$PG_VERSION-postgis-3, postgresql-client-$PG_VERSION,
#      make and gitleaks (make check runs gitleaks; STRICT fails on a skipped gate).
#   2. cluster $PG_VERSION/main on the port from the env file: created if missing, started if down.
#   3. pg_isready on that host and port.
#   4. the role from DATABASE_URL, with LOGIN, its password and CREATEDB (pytest makes hello_test_<pid>_*_test).
#   5. the app and test databases (DATABASE_URL and TEST_DATABASE_URL) owned by that role, PostGIS on both.
#   6. a login as that role to the test database.
#   7. the venv: created with python3 -m venv if missing, then every name==version pin in
#      requirements-dev.txt (and the files it includes) is checked; pip installs on a mismatch.
# Then one summary line.
#
# --dry-run changes nothing (no apt, no cluster, no SQL writes, no pip): it runs the same read-only
# checks and prints WOULD for each change it would make.
#
# Exit: 0 everything is in place (or was fixed), 1 a step failed, 2 bad usage,
#       3 --dry-run found changes to make (and nothing failed).
#
# Settings (environment): ENV_FILE (default <repo>/.env.postgres) holds DATABASE_URL and TEST_DATABASE_URL
# with the role, password, host, port and database names; nothing secret lives in this script.
# PG_VERSION (17), VENV (<repo>/.venv), HELLO_DB_REPO (the repo holding this script), SUDO (sudo, always
# run as `sudo -n` so it fails instead of prompting; set SUDO= when already root).
#
# The SQL that sets a password goes to psql on stdin, never in argv, so it is not in ps or sudo logs.
# That alone is not enough: a failing statement is echoed by psql and logged by the server
# (log_min_error_statement). So role and database names are plain identifiers that are not SQL
# reserved words or pg_*, they are double-quoted in SQL, and the CREATE ROLE session first turns off
# the server statement logs (superuser SETs, it runs as postgres) and psql's statement context, and
# any psql output from it is scrubbed of the password before it is shown.
# The venv is shared by every worktree: pip and venv creation refuse while a pytest or make runs.
#
# Why `set -uo pipefail` without -e: each step reports OK, FIXED, WOULD or FAIL and the script goes on,
# so one summary lists every problem. Read-only checks fail by design (a missing package, a role
# that does not exist yet); -e would stop at the first of them. Every command that matters is
# checked explicitly through act() or an if.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="${HELLO_DB_REPO:-$(dirname "$HERE")}"
ENV_FILE="${ENV_FILE:-$REPO/.env.postgres}"
PG_VERSION="${PG_VERSION:-17}"
VENV="${VENV:-$REPO/.venv}"
SUDO="${SUDO-sudo}"

usage_text() {
  cat <<USAGE
usage: scripts/box_restore.sh [--dry-run]
  Check and repair Postgres $PG_VERSION + PostGIS, make, gitleaks, the cluster, role, databases and
  .venv pins that make check and scripts/strict_run.sh need. Settings come from \$ENV_FILE.
  --dry-run, -n  change nothing; print WOULD for each change
  -h, --help     this text
  exit: 0 ok or fixed, 1 a step failed, 2 bad usage, 3 dry run found changes
USAGE
}
usage() { usage_text >&2; exit 2; }
DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run|-n) DRY=1 ;;
    -h|--help) usage_text; exit 0 ;;
    *) usage ;;
  esac
  shift
done

N_OK=0; N_FIXED=0; N_WOULD=0; N_FAIL=0; FAILS=()
ok()    { N_OK=$((N_OK + 1)); echo "OK     $1"; }
fixed() { N_FIXED=$((N_FIXED + 1)); echo "FIXED  $1"; }
would() { N_WOULD=$((N_WOULD + 1)); echo "WOULD  $1"; }
fail()  { N_FAIL=$((N_FAIL + 1)); FAILS+=("$1"); echo "FAIL   $1"; }
# act <description> <command...>: run it (or only report it with --dry-run)
act() {
  local what=$1; shift
  if [ "$DRY" = 1 ]; then would "$what"; return 0; fi
  if "$@"; then fixed "$what"; return 0; fi
  fail "$what"; return 1
}
summary() {
  if [ "$DRY" = 1 ]; then
    echo "box_restore: DRY RUN: $N_OK ok, $N_WOULD would change, $N_FAIL failed"
  elif [ "$N_FAIL" = 0 ]; then
    echo "box_restore: PASS: $N_OK ok, $N_FIXED fixed"
  else
    echo "box_restore: FAIL: $N_OK ok, $N_FIXED fixed, $N_FAIL failed: $(IFS=';'; echo "${FAILS[*]}")"
  fi
  [ "$N_FAIL" = 0 ] || exit 1
  [ "$DRY" = 1 ] && [ "$N_WOULD" -gt 0 ] && exit 3
  exit 0
}

# --- settings from the env file -------------------------------------------------------------------
env_value() {  # env_value KEY: the last KEY=value line, quotes stripped
  local line
  line=$(grep -E "^[[:space:]]*$1=" "$ENV_FILE" | tail -n 1) || return 1
  line=${line#*=}; line=${line%\"}; line=${line#\"}; line=${line%\'}; line=${line#\'}
  printf '%s' "$line"
}
URL_RE='^postgres(ql)?(\+psycopg)?://([^:@/]+):([^@/]*)@([^:/]+):([0-9]+)/([^/?]+)$'
random_hex() { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }
FRESH_ENV=0
if [ -L "$ENV_FILE" ] && [ ! -e "$ENV_FILE" ]; then
  fail "env file $ENV_FILE is a dangling symlink (not replacing it)"; summary
elif [ ! -e "$ENV_FILE" ]; then
  # A fresh box: the role and env file are made together later (step 4), with a random password
  # that is kept in memory and never printed. If the role already exists the file is not written,
  # since this run cannot know its password (copy or symlink the box's file instead).
  FRESH_ENV=1
  PG_PASS_NEW=$(random_hex)
  APP_URL="postgresql://hello:$PG_PASS_NEW@127.0.0.1:5432/hello"
  TEST_URL="postgresql://hello:$PG_PASS_NEW@127.0.0.1:5432/hello_test"
  echo "       env file $ENV_FILE is missing: role hello, 127.0.0.1:5432, databases hello and hello_test"
else
  mode=$(stat -L -c '%a' "$ENV_FILE")
  if (( 8#$mode & 8#077 )); then
    echo "WARN   $ENV_FILE is mode $mode: the database password is readable by other users"
    act "chmod 600 $ENV_FILE (was $mode)" chmod 600 "$ENV_FILE"
  else
    ok "env file $ENV_FILE mode $mode"
  fi
  APP_URL=$(env_value DATABASE_URL || true)
  TEST_URL=$(env_value TEST_DATABASE_URL || true)
fi
# shellcheck disable=SC2317,SC2329  # called through act
write_env_file() {  # the example with the generated password; 0600 from the first byte, never echoed
  local example="$REPO/.env.postgres.example" text
  if [ -f "$example" ]; then text=$(<"$example"); else text=$'DATABASE_URL=postgresql://USER:PASSWORD@127.0.0.1:5432/hello\nTEST_DATABASE_URL=postgresql://USER:PASSWORD@127.0.0.1:5432/hello_test'; fi
  text=${text//USER:PASSWORD@/hello:$PG_PASS_NEW@}
  text=${text//SECRET_KEY=replace-me/SECRET_KEY=$(random_hex)}
  text=${text//DEV_OWNER_PASSWORD=replace-me/DEV_OWNER_PASSWORD=$(random_hex)}
  # mktemp: unpredictable name, O_EXCL (never follows a planted symlink), mode 0600 from creation
  ENV_TMP=$(umask 077 && mktemp "$(dirname "$ENV_FILE")/.$(basename "$ENV_FILE").XXXXXXXX") || { ENV_TMP=; return 1; }
  if chmod 600 "$ENV_TMP" && printf '%s\n' "$text" > "$ENV_TMP"; then return 0; fi
  rm -f "$ENV_TMP"; ENV_TMP=
  return 1
}
# shellcheck disable=SC2317,SC2329  # called through act
create_role_and_env() {  # a fresh box: env file written (temp) first, then CREATE ROLE, then the file moved in
  write_env_file || { echo "box_restore: could not write a temp env file next to $ENV_FILE" >&2; return 1; }
  if ! create_role; then rm -f "$ENV_TMP"; ENV_TMP=; return 1; fi
  if mv -f -T "$ENV_TMP" "$ENV_FILE"; then ENV_TMP=; return 0; fi
  echo "box_restore: role created but moving the env file failed; the password is in $ENV_TMP (mode 600), move it to $ENV_FILE" >&2
  return 1
}
if ! [[ "$APP_URL" =~ $URL_RE ]]; then
  fail "DATABASE_URL in $ENV_FILE is not postgresql://user:password@host:port/db"; summary
fi
urldecode() {  # %XX escapes in the URL's userinfo (a literal backslash stays a backslash)
  local s=${1//\\/\\\\}
  printf '%b' "${s//%/\\x}"
}
PG_ROLE=${BASH_REMATCH[3]}; PG_PASS=$(urldecode "${BASH_REMATCH[4]}"); PG_HOST=${BASH_REMATCH[5]}
PG_PORT=${BASH_REMATCH[6]}; APP_DB=${BASH_REMATCH[7]}
if ! [[ "$TEST_URL" =~ $URL_RE ]]; then
  fail "TEST_DATABASE_URL in $ENV_FILE is not postgresql://user:password@host:port/db"; summary
fi
TEST_DB=${BASH_REMATCH[7]}
NAME_RE='^[a-z_][a-z0-9_]{0,62}$'
# SQL reserved words (pg_get_keywords() catcode R and T on Postgres 17), role keywords and the
# built-in names: a role called `user` makes CREATE ROLE fail and echo the statement.
RESERVED=" all analyse analyze and any array as asc asymmetric authorization binary both case cast check
 collate collation column concurrently constraint create cross current_catalog current_date current_role
 current_schema current_time current_timestamp current_user default deferrable desc distinct do else end
 except false fetch for foreign freeze from full grant group having ilike in initially inner intersect into
 is isnull join lateral leading left like limit localtime localtimestamp natural not notnull null offset on
 only or order outer overlaps placing primary references returning right select session_user similar some
 symmetric system_user table tablesample then to trailing true union unique user using variadic verbose
 when where window with public none postgres template0 template1 "
RESERVED=${RESERVED//$'\n'/ }
for n in "$PG_ROLE" "$APP_DB" "$TEST_DB"; do
  [[ "$n" =~ $NAME_RE ]] || { fail "role or database name '$n' is not a plain lower-case identifier"; summary; }
  case "$n" in pg_*) fail "role or database name '$n' starts with pg_ (reserved by Postgres)"; summary ;; esac
  case "$RESERVED" in *" $n "*) fail "role or database name '$n' is a Postgres reserved or built-in name"; summary ;; esac
done
case "$TEST_DB" in *_test) ;; *) fail "test database '$TEST_DB' must end in _test (TestingConfig refuses it)"; summary ;; esac
echo "box_restore: Postgres $PG_VERSION at $PG_HOST:$PG_PORT, role $PG_ROLE, databases $APP_DB and $TEST_DB$([ "$DRY" = 1 ] && echo ', dry run')"

N_WOULD_ENV=$N_WOULD  # a dry-run chmod of the env file does not stop the database checks below

# --- 1. packages ----------------------------------------------------------------------------------
PKGS=("postgresql-$PG_VERSION" "postgresql-$PG_VERSION-postgis-3" "postgresql-client-$PG_VERSION" make gitleaks)
installed() { grep -q 'install ok installed' <<< "$(dpkg-query -W -f='${Status}' "$1" 2>/dev/null)"; }  # no pipe: grep -q under pipefail races (SC2337)
MISSING=()
for p in "${PKGS[@]}"; do installed "$p" || MISSING+=("$p"); done
# shellcheck disable=SC2317,SC2329  # reached through act and the helpers below
as_root() { if [ -n "$SUDO" ]; then "$SUDO" -n "$@"; else "$@"; fi; }
as_postgres() { if [ -n "$SUDO" ]; then "$SUDO" -n -u postgres "$@"; else runuser -u postgres -- "$@"; fi; }
# shellcheck disable=SC2317,SC2329  # called through act
apt_install() { as_root apt-get update -q && as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y -q "$@"; }
PKGS_READY=1
if [ ${#MISSING[@]} = 0 ]; then
  ok "packages: ${PKGS[*]}"
else
  act "install packages: ${MISSING[*]}" apt_install "${MISSING[@]}" || PKGS_READY=0
  [ "$DRY" = 1 ] && PKGS_READY=0
fi

# --- 2. cluster -----------------------------------------------------------------------------------
PG_UP=0
if [ "$PKGS_READY" = 0 ] && [ "$DRY" = 1 ]; then
  would "check cluster $PG_VERSION/main after the packages are installed"
elif [ "$PKGS_READY" = 0 ]; then
  fail "cluster $PG_VERSION/main not checked: packages missing"
else
  cl=$(pg_lsclusters 2>/dev/null | awk -v v="$PG_VERSION" '$1 == v && $2 == "main" {print $3, $4}')
  if [ -z "$cl" ]; then
    act "create and start cluster $PG_VERSION/main on port $PG_PORT" \
      as_root pg_createcluster "$PG_VERSION" main --port "$PG_PORT" --start && PG_UP=1
  else
    port=${cl%% *}; state=${cl#* }
    if [ "$port" != "$PG_PORT" ]; then
      fail "cluster $PG_VERSION/main is on port $port, $ENV_FILE wants $PG_PORT (not changing it)"
    elif [ "$state" = online ]; then
      ok "cluster $PG_VERSION/main online on port $PG_PORT"; PG_UP=1
    else
      act "start cluster $PG_VERSION/main (was $state)" as_root pg_ctlcluster "$PG_VERSION" main start && PG_UP=1
    fi
  fi
  [ "$DRY" = 1 ] && [ "$N_WOULD" -gt "$N_WOULD_ENV" ] && PG_UP=0
fi

# --- 3. to 6. server, role, databases, PostGIS, login ---------------------------------------------
admin_sql() { as_postgres psql -X -q -v ON_ERROR_STOP=1 -p "$PG_PORT" "$@"; }
q() { admin_sql -tA "$@" 2>/dev/null | tr -d '[:space:]'; }
# shellcheck disable=SC2317,SC2329  # called through act
sql_in() {  # sql_in DB SQL: the statement goes on stdin, so a password never reaches argv (ps, sudo logs)
  printf '%s\n' "$2" | admin_sql -d "$1"
}
# shellcheck disable=SC2317,SC2329  # called from create_role
scrub() {  # scrub TEXT: TEXT with the password (raw and SQL-quoted) replaced
  local t=$1
  [ -n "$PG_PASS" ] && { t=${t//"$PG_PASS"/[password hidden]}; t=${t//"$pass_sql"/[password hidden]}; }
  printf '%s' "$t"
}
# shellcheck disable=SC2317,SC2329  # called through act
create_role() {  # one psql session on stdin: server statement logs off, terse errors, then CREATE ROLE
  local out rc
  out=$(printf '%s\n' '\set VERBOSITY terse' \
      'SET log_min_error_statement = panic;' "SET log_statement = 'none';" \
      'SET log_min_duration_statement = -1;' 'SET pg_stat_statements.track_utility = off;' \
      "CREATE ROLE \"$PG_ROLE\" LOGIN PASSWORD '$pass_sql' CREATEDB;" | admin_sql -d postgres 2>&1)
  rc=$?
  [ -n "$out" ] && printf '%s\n' "$(scrub "$out")" >&2
  return "$rc"
}
if [ "$PG_UP" = 0 ]; then
  if [ "$DRY" = 1 ] && [ "$N_FAIL" = 0 ]; then
    would "check pg_isready, role $PG_ROLE, databases $APP_DB and $TEST_DB, PostGIS and login once the cluster is up"
    [ "$FRESH_ENV" = 1 ] && would "write $ENV_FILE (mode 600, random password, not shown) with the new role"
  else
    fail "Postgres not up, skipped role, database and PostGIS checks"
  fi
else
  ready=0
  for _ in 1 2 3 4 5 6 7 8 9 10; do pg_isready -q -h "$PG_HOST" -p "$PG_PORT" && { ready=1; break; }; sleep 1; done
  if [ "$ready" = 1 ]; then ok "pg_isready $PG_HOST:$PG_PORT"; else fail "pg_isready $PG_HOST:$PG_PORT"; fi

  if [ "$ready" = 1 ]; then
    pass_sql=${PG_PASS//\'/\'\'}
    createdb_flag=$(q -c "SELECT rolcreatedb FROM pg_roles WHERE rolname = '$PG_ROLE'")
    if [ "$FRESH_ENV" = 1 ] && [ -n "$createdb_flag" ]; then
      # refused before any role change (no ALTER ROLE either)
      fail "role $PG_ROLE exists but $ENV_FILE is missing: not writing a new password or changing the role; copy or symlink the box's .env.postgres there (or rotate on purpose, README)"
    else
      case "$createdb_flag" in
        t) ok "role $PG_ROLE with CREATEDB" ;;
        f) act "grant CREATEDB to role $PG_ROLE" sql_in postgres "ALTER ROLE \"$PG_ROLE\" CREATEDB" ;;
        *) if [ "$FRESH_ENV" = 1 ]; then
             if act "create role $PG_ROLE (LOGIN, random password, CREATEDB)" create_role_and_env; then
               if [ "$DRY" = 1 ]; then would "write $ENV_FILE (mode 600, random password, not shown) with the new role"
               else fixed "write $ENV_FILE (mode 600, random password, not shown)"; FRESH_ENV=0; fi
             fi
           else
             act "create role $PG_ROLE (LOGIN, password from $ENV_FILE, CREATEDB)" create_role
           fi ;;
      esac
    fi
    for db in "$APP_DB" "$TEST_DB"; do
      if [ "$(q -c "SELECT 1 FROM pg_database WHERE datname = '$db'")" = 1 ]; then
        ok "database $db"; db_ok=1
      else
        db_ok=0
        act "create database $db owned by $PG_ROLE" sql_in postgres "CREATE DATABASE \"$db\" OWNER \"$PG_ROLE\"" && [ "$DRY" = 0 ] && db_ok=1
      fi
      if [ "$db_ok" = 0 ]; then
        [ "$DRY" = 1 ] && would "enable PostGIS in $db after it is created"
      elif [ "$(q -d "$db" -c "SELECT 1 FROM pg_extension WHERE extname = 'postgis'")" = 1 ]; then
        ok "PostGIS in $db"
      else
        act "enable PostGIS in $db" sql_in "$db" "CREATE EXTENSION IF NOT EXISTS postgis"
      fi
    done
    if [ "$FRESH_ENV" = 1 ] && [ "$DRY" = 0 ]; then
      :  # no env file to log in with (reported above)
    elif [ "$DRY" = 1 ] && [ "$N_WOULD" -gt "$N_WOULD_ENV" ]; then
      would "check login as $PG_ROLE to $TEST_DB after the changes above"
    elif [ "$(PGPASSWORD="$PG_PASS" psql -X -h "$PG_HOST" -p "$PG_PORT" -U "$PG_ROLE" -d "$TEST_DB" -tAc 'SELECT 1' 2>/dev/null | tr -d '[:space:]')" = 1 ]; then
      ok "login as $PG_ROLE to $TEST_DB"
    else
      fail "login as $PG_ROLE to $TEST_DB (password in $ENV_FILE may not match the role)"
    fi
  fi
fi

# --- 7. python venv and pinned deps ----------------------------------------------------------------
REQ="$REPO/requirements-dev.txt"
pins_ok() {  # every name==version pin in requirements-dev.txt and its -r includes matches the venv
  "$VENV/bin/python" - "$REQ" <<'PY'
import re, sys
from importlib.metadata import version, PackageNotFoundError
from pathlib import Path
bad, seen = [], set()
def walk(path):
    if path in seen:
        return
    seen.add(path)
    for raw in path.read_text().splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.startswith("-r "):
            walk(path.parent / line[3:].strip())
            continue
        m = re.match(r"^([A-Za-z0-9_.-]+)(\[[^\]]*\])?==([^\s;]+)", line)
        if not m:
            continue
        name, want = m.group(1), m.group(3)
        try:
            have = version(name)
        except PackageNotFoundError:
            have = None
        if have != want:
            bad.append(f"{name} {have or 'missing'} (want {want})")
walk(Path(sys.argv[1]))
if bad:
    print("; ".join(bad))
    sys.exit(1)
PY
}
# shellcheck disable=SC2317,SC2329  # called through act
venv_create() { python3 -m venv "$VENV" && "$VENV/bin/pip" install -q -r "$REQ"; }
# shellcheck disable=SC2317,SC2329  # called through act
pip_sync() { "$VENV/bin/pip" install -q -r "$REQ"; }
venv_busy() {  # a pytest or make run would be using the shared venv
  pgrep -x make >/dev/null 2>&1 || pgrep -f -- '(^|[ /])pytest( |$)|-m pytest' >/dev/null 2>&1
}
venv_change() {  # venv_change <description> <command...>: refuse while busy, warn otherwise
  local what=$1; shift
  if [ "$DRY" = 1 ]; then would "$what"; return 1; fi
  if venv_busy; then
    fail "$what: refused, a pytest or make process is running and shares $VENV (retry when idle)"
    return 1
  fi
  echo "WARN   $what changes the venv every worktree shares; nothing else is running now"
  act "$what" "$@"
}
if [ ! -x "$VENV/bin/python" ]; then
  if venv_change "create venv $VENV and pip install -r requirements-dev.txt" venv_create \
      && [ -x "$VENV/bin/python" ]; then
    if out=$(pins_ok); then ok "venv pins match requirements-dev.txt"; else fail "venv pins after install: $out"; fi
  fi
elif out=$(pins_ok); then
  ok "venv $VENV, pins match requirements-dev.txt"
else
  echo "       pins off: $out"
  if venv_change "pip install -r requirements-dev.txt into $VENV" pip_sync; then
    if out=$(pins_ok); then ok "venv pins match requirements-dev.txt"; else fail "venv pins still off: $out"; fi
  fi
fi

summary
