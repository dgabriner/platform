#!/usr/bin/env bash
# Pull one reviewed Platform Base commit onto DreamHost shared hosting over HTTPS.
#
# Runs on the server as the site's shell user (no root). Danny runs it once by hand, then a
# DreamHost cron job runs it every 15 minutes. See docs/deploy-dreamhost.md.
#
#   update.sh                    deploy the SHA in ~/platform-data/deploy-sha
#   update.sh SHA                deploy SHA
#   update.sh --rollback [SHA]   switch back to a release already in ~/releases, no pip, no migrate,
#                                only if the database's alembic revision is one that release has
#
# Which commit: the SHA argument if given, else the SHA in ~/platform-data/deploy-sha. That pin
# file is the approval step: only Danny writes the reviewed SHA into it, and cron only redeploys
# that SHA. There is no fallback to the tip of main: with no argument and no pin the script
# prints "no pin, nothing deployed" to stderr, changes nothing (no fetch, no lock, no symlink)
# and exits 1. The pin file must be a regular file owned by this user and not writable by group
# or others. The commit must be a full 40 character SHA that is on the fetched main branch.
# Only refs/heads/main is fetched, never another branch.
#
# The releases repo URL has no default: PLATFORM_REPO_URL must be set in platform.env.
# The read-only token (a GitHub fine-grained token, Contents: Read, for the private releases
# repo) lives in ~/platform-data/github-token (Danny creates it; agents never hold it). The file
# must be a regular file owned by this user with mode 600. Git reads it through GIT_ASKPASS
# (this same script), so the token never appears in argv, the environment, the remote URL,
# process listings, or the log.
#
# Layout: ~/releases/<sha> holds a git archive of the commit, ~/platform-base is a symlink to
# the live release, swapped atomically. Before the swap the database is backed up, requirements
# are installed into ~/venv-platform and migrations run. A second run at the same SHA does
# nothing. Routine lines go only to ~/platform-data/update.log; REFUSED and FAILED lines also go
# to stderr, so cron mails only when something is wrong.
#
# Failed-state latch: once the script starts changing things it writes
# ~/platform-data/update.failed (SHA, time, step, in-progress) before each step and deletes it only
# after full success. A failure, TERM, INT, HUP, or even SIGKILL therefore leaves the latch on
# disk, and every later run refuses until Danny has looked and deleted that file.
set -eu
set -o pipefail

# Askpass mode: git runs "$0 'Username for ...'" or "$0 'Password for ...'".
if [ "${DH_UPDATE_ASKPASS:-}" = "1" ]; then
    case "${1:-}" in
        Username*) printf '%s\n' "${PLATFORM_GIT_USER:-x-access-token}" ;;
        Password*) head -n 1 "$DH_UPDATE_TOKEN_FILE" | tr -d '\r\n' ; printf '\n' ;;
        *) exit 1 ;;
    esac
    exit 0
fi

umask 077
HOME_DIR="${PLATFORM_HOME:-$HOME}"
DATA_DIR="${PLATFORM_DATA_DIR:-$HOME_DIR/platform-data}"
TOKEN_FILE="${PLATFORM_TOKEN_FILE:-$DATA_DIR/github-token}"
PIN_FILE="${PLATFORM_PIN_FILE:-$DATA_DIR/deploy-sha}"
ENV_FILE_PATH="${PLATFORM_ENV_FILE:-$DATA_DIR/platform.env}"
DB_FILE_OVERRIDE="${PLATFORM_DB_FILE:-}"
DB_FILE="${PLATFORM_DB_FILE:-$DATA_DIR/platform.db}"
BACKUP_DIR="${PLATFORM_BACKUP_DIR:-$DATA_DIR/backups}"
LOG_FILE="${PLATFORM_LOG_FILE:-$DATA_DIR/update.log}"
FAILED_FILE="$DATA_DIR/update.failed"
RELEASES="${PLATFORM_RELEASES:-$HOME_DIR/releases}"
CURRENT="${PLATFORM_CURRENT:-$HOME_DIR/platform-base}"
CACHE="${PLATFORM_CACHE:-$HOME_DIR/.platform-base-cache.git}"
VENV="${PLATFORM_VENV:-$HOME_DIR/venv-platform}"
WEB_ROOT="${PLATFORM_WEB_ROOT:-$HOME_DIR/platform.sourflour.org}"

stamp_now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# Routine progress: the log file only.
log() {
    printf '%s update.sh: %s\n' "$(stamp_now)" "$*" >> "$LOG_FILE" 2>/dev/null || true
}

# Something Danny must see: the log file and stderr.
shout() {
    log "$*"
    printf 'update.sh: %s\n' "$*" >&2
}

die() {
    shout "REFUSED: $*"
    exit 1
}

[ -d "$DATA_DIR" ] || { printf 'update.sh: REFUSED: %s does not exist\n' "$DATA_DIR" >&2; exit 1; }

ROLLBACK=0
if [ "${1:-}" = "--rollback" ]; then
    ROLLBACK=1
    shift
fi
case "${1:-}" in -*) die "unknown option ${1}" ;; esac
[ "$#" -le 1 ] || die "too many arguments"

check_pin_file() {
    [ ! -L "$PIN_FILE" ] || die "pin file $PIN_FILE is a symlink"
    [ -f "$PIN_FILE" ] || die "pin file $PIN_FILE is not a regular file"
    [ "$(stat -c %u "$PIN_FILE")" = "$(id -u)" ] || die "pin file $PIN_FILE is not owned by this user"
    pin_mode="$(stat -c %a "$PIN_FILE")"
    [ $(( 0$pin_mode & 022 )) -eq 0 ] || die "pin file $PIN_FILE is writable by group or others; run chmod 600 on it"
}

# Which SHA, decided before anything is fetched, locked or linked.
PIN=""
if [ -e "$PIN_FILE" ] || [ -L "$PIN_FILE" ]; then
    check_pin_file
    PIN="$(head -n 1 "$PIN_FILE" | tr -d ' \r\n')"
fi
if [ "$#" -ge 1 ]; then
    WANT="$1"; SOURCE="argument"
elif [ -n "$PIN" ] || [ -f "$PIN_FILE" ]; then
    WANT="$PIN"; SOURCE="$PIN_FILE"
else
    log "no pin, nothing deployed"
    printf 'no pin, nothing deployed\n' >&2
    exit 1
fi
[[ "$WANT" =~ ^[0-9a-f]{40}$ ]] || die "SHA from $SOURCE must be a full 40 character lowercase SHA"
if [ "$ROLLBACK" = "1" ] && [ "$PIN" != "$WANT" ]; then
    die "rollback to $WANT needs that SHA in $PIN_FILE first, so cron stays on it"
fi

# Read KEY from platform.env only (never the inherited environment). Accepts KEY=v,
# export KEY=v and KEY = v, with optional quotes. Prints the value; returns 1 when there is no line.
env_value() {
    local key="$1" line value
    [ -f "$ENV_FILE_PATH" ] || return 1
    line="$(grep -E "^[[:space:]]*(export[[:space:]]+)?${key}[[:space:]]*=" "$ENV_FILE_PATH" | tail -n 1 || true)"
    [ -n "$line" ] || return 1
    value="${line#*=}"
    value="${value%$'\r'}"
    value="$(printf '%s' "$value" | sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//')"
    if [[ "$value" =~ ^\"(.*)\"$ ]] || [[ "$value" =~ ^\'(.*)\'$ ]]; then
        value="${BASH_REMATCH[1]}"
    fi
    printf '%s' "$value"
}

# The releases repo has no default: Danny sets PLATFORM_REPO_URL in platform.env.
if [ "$ROLLBACK" = "0" ]; then
    REPO_URL="$(env_value PLATFORM_REPO_URL || true)"
    [ -n "$REPO_URL" ] || die "PLATFORM_REPO_URL is not set in $ENV_FILE_PATH; Danny adds that line (setup step 4 in docs/deploy-dreamhost.md)"
    [ "$(stat -c %u "$ENV_FILE_PATH")" = "$(id -u)" ] || die "settings file $ENV_FILE_PATH is not owned by this user"
    [ $(( 0$(stat -c %a "$ENV_FILE_PATH") & 022 )) -eq 0 ] || die "settings file $ENV_FILE_PATH is writable by group or others; run chmod 600 on it"
    case "$REPO_URL" in
        https://*) ;;
        http://127.0.0.1:*)
            # Only the offline tests serve plain HTTP, and only on loopback.
            [ "${PLATFORM_TEST_ALLOW_LOOPBACK_HTTP:-}" = "1" ] || die "repo URL must be https:// (got a different scheme)" ;;
        *) die "repo URL must be https:// (got a different scheme)" ;;
    esac
    case "$REPO_URL" in
        *@*) die "repo URL must not carry a user or token; the token belongs in $TOKEN_FILE" ;;
    esac
fi

# One run at a time: flock when the system has it, else an atomic mkdir with a pid file.
STEP=""
ARMED=0
LOCK_DIR=""
CHILD=""

# Write the in-progress latch before a step starts, atomically, mode 600.
set_step() {
    STEP="$1"
    printf 'sha=%s time=%s step=%s %s\n' "$WANT" "$(stamp_now)" "$STEP" "${2:-in-progress}" \
        > "$FAILED_FILE.tmp"
    chmod 600 "$FAILED_FILE.tmp"
    mv -f "$FAILED_FILE.tmp" "$FAILED_FILE"
}

arm() {
    ARMED=1
    set_step "$1"
}

# Full success: the only place the latch is removed.
disarm() {
    rm -f "$FAILED_FILE"
    ARMED=0
}

on_exit() {
    rc=$?
    trap - TERM INT HUP
    if [ "$rc" -ne 0 ] && [ "$ARMED" = "1" ]; then
        set_step "$STEP" failed 2>/dev/null || true
        shout "FAILED at step $STEP for $WANT; $FAILED_FILE stays, later runs refuse until it is deleted"
    fi
    [ -z "${TMP_RELEASE:-}" ] || rm -rf "$TMP_RELEASE"
    [ -z "${TMP_LINK:-}" ] || rm -f "$TMP_LINK"
    [ -z "$LOCK_DIR" ] || rm -rf "$LOCK_DIR"
    exit "$rc"
}
on_signal() {
    # Stop our own child (pip, flask or the backup), keep the latch, exit 1.
    [ -z "$CHILD" ] || kill -TERM "$CHILD" 2>/dev/null || true
    exit 1
}
trap on_exit EXIT
trap on_signal TERM INT HUP

# Run one step's command in the background so a signal is handled at once, with the lock fd
# closed so an orphaned child can never hold the lock.
run_child() {
    local rc=0
    ( cd "$TARGET" && exec "$@" ) >> "$LOG_FILE" 2>&1 9>&- &
    CHILD=$!
    wait "$CHILD" || rc=$?
    CHILD=""
    return "$rc"
}

if command -v flock >/dev/null 2>&1 && [ -z "${PLATFORM_TEST_NO_FLOCK:-}" ]; then
    exec 9>>"$DATA_DIR/update.lock"
    if ! flock -n 9; then
        log "another update is running (flock held); nothing to do"
        exit 0
    fi
else
    if ! mkdir "$DATA_DIR/update.lock.d" 2>/dev/null; then
        old_pid="$(cat "$DATA_DIR/update.lock.d/pid" 2>/dev/null || true)"
        if [ -z "$old_pid" ] || kill -0 "$old_pid" 2>/dev/null; then
            # An empty pid file means a run is starting right now; treat it as busy.
            log "another update is running (pid ${old_pid:-starting}); nothing to do"
            exit 0
        fi
        rm -rf "$DATA_DIR/update.lock.d"
        mkdir "$DATA_DIR/update.lock.d" || die "could not take the lock $DATA_DIR/update.lock.d"
    fi
    LOCK_DIR="$DATA_DIR/update.lock.d"
    printf '%s\n' "$$" > "$LOCK_DIR/pid"
fi

# We hold the lock, so a latch on disk belongs to a run that failed or was killed.
if [ -e "$FAILED_FILE" ] || [ -L "$FAILED_FILE" ]; then
    die "an earlier run failed ($(tr '\n' ' ' < "$FAILED_FILE" 2>/dev/null)); check update.log, fix it, then delete $FAILED_FILE"
fi

# One resolver for the database, used by the backup and by the rollback check.
# Reads DATABASE_URL only from platform.env (never the inherited environment); no line means
# the default SQLite file. Sets DB_KIND (sqlite or postgres) and DB_TARGET (path or URL).
resolve_db() {
    DB_KIND="sqlite"; DB_TARGET="$DB_FILE"
    local value
    grep -Eq '^[[:space:]]*(export[[:space:]]+)?DATABASE_URL[[:space:]]*=' "$ENV_FILE_PATH" 2>/dev/null || return 0
    value="$(env_value DATABASE_URL || true)"
    case "$value" in
        sqlite:////*)
            DB_KIND="sqlite"; DB_TARGET="${value#sqlite:///}" ;;
        postgresql://?*|postgresql+psycopg://?*|postgres://?*)
            DB_KIND="postgres"; DB_TARGET="$value" ;;
        "")
            die "DATABASE_URL in $ENV_FILE_PATH is empty; remove the line to use $DB_FILE or set a full URL" ;;
        sqlite:*)
            die "DATABASE_URL in $ENV_FILE_PATH is malformed: SQLite needs an absolute path, sqlite:////home/<user>/platform-data/platform.db" ;;
        *)
            die "DATABASE_URL in $ENV_FILE_PATH is malformed or not sqlite or postgres" ;;
    esac
    if [ "$DB_KIND" = "sqlite" ] && [ -n "$DB_FILE_OVERRIDE" ] && [ "$DB_FILE_OVERRIDE" != "$DB_TARGET" ]; then
        die "PLATFORM_DB_FILE ($DB_FILE_OVERRIDE) and DATABASE_URL in $ENV_FILE_PATH ($DB_TARGET) disagree"
    fi
    return 0
}

TARGET="$RELEASES/$WANT"

# Print the live database's alembic revision ids, one per line. Exit 3 when the database or its
# alembic_version table is missing, 5 when Postgres cannot be reached or logged into, 6 when the
# SQLite file was somehow opened writable, 7 when the venv lacks SQLAlchemy. Read only: SQLite opens with mode=ro (and proves a write
# fails), Postgres runs in a READ ONLY transaction with connect_timeout=10, and its URL is passed
# through the environment, never argv.
db_revisions() {
    local py=python3
    [ -x "$VENV/bin/python" ] && py="$VENV/bin/python"
    if [ "$DB_KIND" = "sqlite" ]; then
        "$py" - "$DB_TARGET" 9>&- <<'PY'
import sqlite3, sys
from urllib.parse import quote
try:
    con = sqlite3.connect(f"file:{quote(sys.argv[1])}?mode=ro", uri=True, isolation_level=None)
    rows = con.execute("select version_num from alembic_version").fetchall()
except sqlite3.Error:
    sys.exit(3)
try:
    con.execute("begin")
    con.execute("create table update_sh_write_probe (x)")
    con.execute("rollback")
    sys.exit(6)
except sqlite3.OperationalError:
    pass
if not rows:
    sys.exit(3)
for (rev,) in rows:
    print(rev)
PY
    else
        DH_DB_URL="$DB_TARGET" "$VENV/bin/python" - 9>&- <<'PY'
import os, sys
try:
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import ProgrammingError, SQLAlchemyError
except ImportError:
    sys.exit(7)
url = os.environ.pop("DH_DB_URL")
try:
    con = create_engine(url, connect_args={"connect_timeout": 10}).connect()
except SQLAlchemyError:
    sys.exit(5)
try:
    con.execute(text("SET TRANSACTION READ ONLY"))
    rows = con.execute(text("select version_num from alembic_version")).fetchall()
except ProgrammingError:
    sys.exit(3)
except SQLAlchemyError:
    sys.exit(5)
finally:
    con.close()
if not rows:
    sys.exit(3)
for (rev,) in rows:
    print(rev)
PY
    fi
}

swap_link() {
    TMP_LINK="$HOME_DIR/.platform-base-link-$$"
    ln -s "$TARGET" "$TMP_LINK"
    mv -T "$TMP_LINK" "$CURRENT"
    TMP_LINK=""
    if [ -f "$WEB_ROOT/dispatch.fcgi" ]; then
        touch "$WEB_ROOT/dispatch.fcgi"
    fi
}

if [ "$ROLLBACK" = "1" ]; then
    # No fetch, no token, no pip, no migrate: Danny has already restored the matching backup.
    [ -f "$TARGET/.release-sha" ] && [ "$(cat "$TARGET/.release-sha")" = "$WANT" ] \
        || die "rollback target $TARGET is not a complete release already on this server"
    MAIN_SHA="$(git -C "$CACHE" rev-parse --verify -q refs/remotes/deploy/main 2>/dev/null || true)"
    [ -n "$MAIN_SHA" ] || die "no fetched main in $CACHE to check the rollback target against"
    git -C "$CACHE" merge-base --is-ancestor "$WANT" "$MAIN_SHA" 2>/dev/null \
        || die "rollback target $WANT is not on main ($MAIN_SHA)"
    if [ -L "$CURRENT" ] && [ "$(readlink "$CURRENT")" = "$TARGET" ]; then
        log "already at $WANT; nothing to do"
        exit 0
    fi
    # The database must be at the target release's head (restore the backup first).
    resolve_db
    rc=0
    revs="$(db_revisions)" || rc=$?
    case "$rc" in
        0) ;;
        5) die "rollback refused: could not connect to or log into the Postgres database in DATABASE_URL (check the host, password and server)" ;;
        6) die "rollback refused: the SQLite database opened writable during the read only check" ;;
        7) die "rollback refused: $VENV/bin/python cannot import SQLAlchemy to read the Postgres database" ;;
        *) die "rollback refused: the live database has no alembic_version table (or cannot be read); restore the backup first" ;;
    esac
    [ -n "$revs" ] || die "rollback refused: the live database has no alembic_version table (or cannot be read); restore the backup first"
    while IFS= read -r rev; do
        [[ "$rev" =~ ^[A-Za-z0-9_]+$ ]] || die "rollback refused: odd alembic revision id in the database"
        grep -rEq --include='*.py' "^revision = ['\"]${rev}['\"]" "$TARGET/migrations/versions" 2>/dev/null \
            || die "rollback refused: the database is at revision $rev, which release $WANT does not have; restore the backup taken before the newer release first"
        if grep -rEq --include='*.py' "^down_revision = .*['\"]${rev}['\"]" "$TARGET/migrations/versions" 2>/dev/null; then
            die "rollback refused: the database is at revision $rev, but release $WANT has newer migrations on top of it (the database is not at that release's head)"
        fi
    done <<< "$revs"
    log "rollback check: database revision $(printf '%s' "$revs" | tr '\n' ' ')is the head of $WANT"
    PREVIOUS="$(readlink "$CURRENT" 2>/dev/null || true)"
    arm swap
    swap_link
    disarm
    log "rolled back to $WANT without pip or migrate (previous ${PREVIOUS:-none})"
    exit 0
fi

# The token file: a regular file, ours, mode 600, not empty.
[ -e "$TOKEN_FILE" ] || die "token file $TOKEN_FILE is missing (Danny creates it, see docs/deploy-dreamhost.md)"
[ ! -L "$TOKEN_FILE" ] || die "token file $TOKEN_FILE is a symlink"
[ -f "$TOKEN_FILE" ] || die "token file $TOKEN_FILE is not a regular file"
[ "$(stat -c %u "$TOKEN_FILE")" = "$(id -u)" ] || die "token file $TOKEN_FILE is not owned by this user"
[ "$(stat -c %a "$TOKEN_FILE")" = "600" ] || die "token file $TOKEN_FILE must be mode 600; run chmod 600 on it"
[ -s "$TOKEN_FILE" ] || die "token file $TOKEN_FILE is empty"

SELF="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
[ -x "$SELF" ] || die "$SELF is not executable; run chmod 700 on it"

git_remote() {
    # No stored credential helpers, no prompts, no tracing; the token reaches git only via askpass.
    env -u GIT_TRACE -u GIT_TRACE_CURL -u GIT_CURL_VERBOSE -u GIT_TRACE_PACKET \
        DH_UPDATE_ASKPASS=1 DH_UPDATE_TOKEN_FILE="$TOKEN_FILE" GIT_ASKPASS="$SELF" \
        GIT_TERMINAL_PROMPT=0 GIT_CONFIG_NOSYSTEM=1 \
        git -c credential.helper= -c core.askPass="$SELF" -C "$CACHE" "$@"
}

[ -d "$CACHE" ] || git init -q --bare "$CACHE"

# Fetch only main from the remote. A failed fetch is not latched (GitHub may just be down).
FETCH_ERR="$DATA_DIR/.update-fetch.err"
if ! git_remote fetch -q --no-tags "$REPO_URL" "+refs/heads/main:refs/remotes/deploy/main" 2>"$FETCH_ERR"; then
    while IFS= read -r l; do log "  git: $l"; done < <(head -n 5 "$FETCH_ERR")
    rm -f "$FETCH_ERR"
    die "could not fetch main from $REPO_URL"
fi
rm -f "$FETCH_ERR"
MAIN_SHA="$(git -C "$CACHE" rev-parse --verify refs/remotes/deploy/main)"

GOT="$(git -C "$CACHE" rev-parse --verify -q "$WANT^{commit}" 2>/dev/null || true)"
[ "$GOT" = "$WANT" ] || die "commit $WANT (from $SOURCE) was not found in the fetched main"
git -C "$CACHE" merge-base --is-ancestor "$WANT" "$MAIN_SHA" || die "commit $WANT is not on main ($MAIN_SHA)"

if [ -L "$CURRENT" ] && [ "$(readlink "$CURRENT")" = "$TARGET" ] && [ -f "$TARGET/.release-sha" ]; then
    log "already at $WANT; nothing to do"
    exit 0
fi

# Unpack exactly that commit into releases/<sha> (reuse a complete earlier unpack).
mkdir -p "$RELEASES"
if [ ! -f "$TARGET/.release-sha" ]; then
    rm -rf "$TARGET"
    TMP_RELEASE="$RELEASES/.tmp-$WANT-$$"
    mkdir "$TMP_RELEASE"
    git -C "$CACHE" archive --format=tar "$WANT" | tar -x -C "$TMP_RELEASE" \
        || die "could not unpack $WANT (git archive or tar failed)"
    printf '%s\n' "$WANT" > "$TMP_RELEASE/.release-sha"
    mv "$TMP_RELEASE" "$TARGET"
    TMP_RELEASE=""
fi
[ "$(cat "$TARGET/.release-sha")" = "$WANT" ] || die "$TARGET/.release-sha does not match $WANT"

PREVIOUS="$(readlink "$CURRENT" 2>/dev/null || true)"
FIRST_INSTALL=0
if [ ! -e "$CURRENT" ] && [ ! -L "$CURRENT" ]; then
    FIRST_INSTALL=1
else
    # Preconditions, checked before anything changes so a missing file never latches.
    [ -f "$ENV_FILE_PATH" ] || die "settings file $ENV_FILE_PATH is missing"
    [ -x "$VENV/bin/pip" ] && [ -x "$VENV/bin/flask" ] || die "virtualenv $VENV is missing pip or flask"
fi
resolve_db

# From here on the latch is on disk until full success.
arm backup

# Back up the database before anything touches it.
if [ "$DB_KIND" = "postgres" ]; then
    log "DATABASE_URL is Postgres: update.sh backs up SQLite only, take a pg_dump yourself"
elif [ -f "$DB_TARGET" ]; then
    mkdir -p "$BACKUP_DIR"
    backup="$BACKUP_DIR/platform-$(date -u +%Y%m%d%H%M%S)-$$-before-${WANT:0:12}.db"
    [ ! -e "$backup" ] || die "backup $backup already exists"
    if [ -x "$VENV/bin/python" ]; then
        # SQLite online backup, safe while the site is serving.
        run_child "$VENV/bin/python" -c 'import sqlite3, sys
src = sqlite3.connect(sys.argv[1]); dst = sqlite3.connect(sys.argv[2])
src.backup(dst); dst.close(); src.close()' "$DB_TARGET" "$backup" || die "database backup failed"
    else
        cp -p "$DB_TARGET" "$backup" || die "database backup failed"
    fi
    chmod 600 "$backup"
    log "backed up $DB_TARGET to $backup"
fi

# Install requirements and migrate, unless nothing is live yet (first install).
if [ "$FIRST_INSTALL" = "1" ]; then
    log "first install: $CURRENT does not exist yet, skipping pip and db upgrade (finish the Install steps, then run again)"
else
    set_step pip
    # Note: this installs into the live virtualenv before the swap (see docs).
    run_child "$VENV/bin/pip" install -q -r requirements.txt \
        && run_child "$VENV/bin/pip" install -q --require-hashes -r deploy/dreamhost/requirements-dreamhost.txt \
        || die "pip install failed for $WANT; the live link is unchanged"
    set_step migrate
    run_child env ENV_FILE="$ENV_FILE_PATH" "$VENV/bin/flask" --app wsgi db upgrade \
        || die "db upgrade failed for $WANT; the live link is unchanged, restore the backup if the database changed"
fi

set_step swap
swap_link
disarm
log "switched to $WANT (from $SOURCE; previous ${PREVIOUS:-none})"
