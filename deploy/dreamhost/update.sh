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
# Follow mode (test site only, Danny's choice Dec 23, 2026): a pin file whose first line is
# exactly "follow-main" deploys the tip of the fetched main on every run, so the site tracks
# main within one cron period. It is read only from the pin file (never an argument) and never
# for --rollback. Every other check still applies to the resolved SHA (on main, backup before
# migrate, the failed-run latch). To freeze the site, write a full SHA into the pin again.
#
# The releases repo URL has no default: PLATFORM_REPO_URL must be set in platform.env.
# platform.env must be the real file, ours, exactly mode 600, checked before any value is read.
# Values are read with python-dotenv from the venv, exactly as the app reads them; once a release
# is live DATABASE_URL is required and its SQLite file must exist, so nothing migrates unbacked.
# The read-only token (a GitHub fine-grained token, Contents: Read, for the private releases
# repo) lives in ~/platform-data/github-token (Danny saves it there; only Prime holds a copy, per Danny's token exception in docs/deploy-dreamhost.md). The file
# must be a regular file owned by this user with mode 600. Git reads it through GIT_ASKPASS
# (this same script), so the token never appears in argv, the environment, the remote URL,
# process listings, or the log.
#
# Stalls: git gives up when under 1 byte/s arrives for PLATFORM_GIT_STALL_SECONDS (default 120,
# whole seconds 1 to 9999; a line in platform.env wins over the environment, an empty value is
# refused). That curl limit does not cover an https server stuck in the TLS handshake, or one that
# trickles bytes, so the fetch also runs under `timeout -k 10` and is stopped after three times
# the stall seconds. Without GNU timeout the script refuses before anything changes.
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
FOLLOW=0
if [ "$#" -eq 0 ] && [ "$PIN" = "follow-main" ]; then
    [ "$ROLLBACK" = "0" ] || die "rollback needs a full SHA in $PIN_FILE, not follow-main"
    FOLLOW=1; WANT=""; SOURCE="$PIN_FILE, following main"
else
    [[ "$WANT" =~ ^[0-9a-f]{40}$ ]] || die "SHA from $SOURCE must be a full 40 character lowercase SHA"
fi
if [ "$ROLLBACK" = "1" ] && [ "$PIN" != "$WANT" ]; then
    die "rollback to $WANT needs that SHA in $PIN_FILE first, so cron stays on it"
fi

# The settings file holds SECRET_KEY, so it must be the real file (not a symlink), ours and
# exactly mode 600, checked before any value is read from it.
[ ! -L "$ENV_FILE_PATH" ] || die "settings file $ENV_FILE_PATH is a symlink; it must be the real file"
[ -e "$ENV_FILE_PATH" ] || die "settings file $ENV_FILE_PATH is missing; Danny creates it with the PLATFORM_REPO_URL line (setup step 4 in docs/deploy-dreamhost.md)"
[ -f "$ENV_FILE_PATH" ] || die "settings file $ENV_FILE_PATH is not a regular file"
[ "$(stat -c %u "$ENV_FILE_PATH")" = "$(id -u)" ] || die "settings file $ENV_FILE_PATH is not owned by this user"
[ "$(stat -c %a "$ENV_FILE_PATH")" = "600" ] || die "settings file $ENV_FILE_PATH must be mode 600; run chmod 600 on it"

# First install means nothing is live yet. Checked again under the lock.
FIRST_INSTALL=0
if [ ! -e "$CURRENT" ] && [ ! -L "$CURRENT" ]; then
    FIRST_INSTALL=1
fi

# Settings are read the way the app reads them: python-dotenv's dotenv_values from the venv, so
# inline "# comments", quotes, export and ${VAR} expand exactly as they do for the app and for
# "flask db upgrade" (which inherits this environment). Each line is KEY=absent, KEY=novalue,
# KEY=multiline or KEY=set:<value>.
read_settings() {
    "$VENV/bin/python" - "$ENV_FILE_PATH" PLATFORM_REPO_URL DATABASE_URL PLATFORM_GIT_STALL_SECONDS 9>&- <<'PY'
import sys
try:
    from dotenv import dotenv_values
except ImportError:
    sys.exit(7)
values = dotenv_values(sys.argv[1])
for key in sys.argv[2:]:
    if key not in values:
        print(key + "=absent")
    elif values[key] is None:
        print(key + "=novalue")
    elif "\n" in values[key] or "\r" in values[key]:
        print(key + "=multiline")
    else:
        print(key + "=set:" + values[key])
PY
}

# Only before the first install, when there is no venv with python-dotenv yet: a strict reader
# that accepts just one plain KEY=value line (optionally export, spaces or matching quotes) and
# refuses anything dotenv might read differently (comments, ${...}, backslashes, repeats).
strict_setting() {
    local key="$1" lines chars='[A-Za-z0-9._:/%+=?&@~-]'
    lines="$(grep -E "^[[:space:]]*(export[[:space:]]+)?${key}[[:space:]]*=" "$ENV_FILE_PATH" || true)"
    [ -n "$lines" ] || { printf '%s=absent\n' "$key"; return 0; }
    [ "$(printf '%s\n' "$lines" | wc -l)" -eq 1 ] \
        || die "$key appears more than once in $ENV_FILE_PATH; keep one line"
    lines="${lines%$'\r'}"
    local re="^[[:space:]]*(export[[:space:]]+)?${key}[[:space:]]*=[[:space:]]*(${chars}*|\"(${chars}*)\"|'(${chars}*)')[[:space:]]*$"
    [[ "$lines" =~ $re ]] || die "$key in $ENV_FILE_PATH is not a plain $key=value line, and $VENV has no python-dotenv yet to read it the way the app does; write it plainly or finish the Install steps first"
    case "${BASH_REMATCH[2]}" in
        \"*|\'*) printf '%s=set:%s\n' "$key" "${BASH_REMATCH[3]}${BASH_REMATCH[4]}" ;;
        *) printf '%s=set:%s\n' "$key" "${BASH_REMATCH[2]}" ;;
    esac
}

# SETTINGS_BY says which reader ran; anything that migrates insists on dotenv (resolve_db).
SETTINGS_BY="dotenv"
rc=7
if [ -x "$VENV/bin/python" ]; then
    rc=0
    SETTINGS="$(read_settings)" || rc=$?
fi
if [ "$rc" -eq 7 ]; then
    SETTINGS_BY="strict"
    SETTINGS="$(strict_setting PLATFORM_REPO_URL && strict_setting DATABASE_URL \
        && strict_setting PLATFORM_GIT_STALL_SECONDS)" || exit 1
elif [ "$rc" -ne 0 ]; then
    die "could not read $ENV_FILE_PATH with python-dotenv"
fi

# Print KEY's value from SETTINGS. Returns 3 when the file has no such key; a REFUSED (exit 1)
# for a key without a value or one spanning lines.
setting() {
    local line
    line="$(printf '%s\n' "$SETTINGS" | grep -E "^$1=" | head -n 1)"
    case "$line" in
        "$1=set:"*) printf '%s' "${line#"$1=set:"}" ;;
        "$1=absent"|"") return 3 ;;
        "$1=novalue") die "$1 in $ENV_FILE_PATH has no = value" ;;
        *) die "$1 in $ENV_FILE_PATH spans several lines" ;;
    esac
}

# The releases repo has no default: Danny sets PLATFORM_REPO_URL in platform.env.
if [ "$ROLLBACK" = "0" ]; then
    rc=0
    REPO_URL="$(setting PLATFORM_REPO_URL)" || rc=$?
    [ "$rc" -eq 0 ] || [ "$rc" -eq 3 ] || exit 1
    [ -n "$REPO_URL" ] || die "PLATFORM_REPO_URL is not set in $ENV_FILE_PATH; Danny adds that line (setup step 4 in docs/deploy-dreamhost.md)"
    case "$REPO_URL" in
        https://*) ;;
        http://127.0.0.1:*)
            # Only the offline tests serve plain HTTP, and only on loopback.
            [ "${PLATFORM_TEST_ALLOW_LOOPBACK_HTTP:-}" = "1" ] || die "repo URL must be https:// (got a different scheme)" ;;
        *) die "repo URL must be https:// (got a different scheme)" ;;
    esac
    case "$REPO_URL" in
        *@*) die "repo URL must not carry a user or token; the token belongs in $TOKEN_FILE" ;;
        *[[:space:]]*) die "repo URL in $ENV_FILE_PATH contains spaces" ;;
    esac

    # How long a fetch may stall. A line in platform.env wins (it is read like every other
    # setting); without one the environment is used, then the default 120. An empty value in
    # either place is refused, never taken as the default.
    rc=0
    STALL_SECONDS="$(setting PLATFORM_GIT_STALL_SECONDS)" || rc=$?
    if [ "$rc" -eq 0 ]; then
        STALL_FROM="$ENV_FILE_PATH"
    elif [ "$rc" -eq 3 ] && [ -n "${PLATFORM_GIT_STALL_SECONDS+set}" ]; then
        STALL_SECONDS="$PLATFORM_GIT_STALL_SECONDS"; STALL_FROM="the environment"
    elif [ "$rc" -eq 3 ]; then
        STALL_SECONDS=120; STALL_FROM="the default"
    else
        exit 1
    fi
    [ -n "$STALL_SECONDS" ] || die "PLATFORM_GIT_STALL_SECONDS from $STALL_FROM is empty; set a whole number of seconds from 1 to 9999 or remove it (default 120)"
    # Spelled-out digits: a [0-9] range could match other characters in some locales.
    [[ "$STALL_SECONDS" =~ ^[123456789][0123456789]{0,3}$ ]] \
        || die "PLATFORM_GIT_STALL_SECONDS from $STALL_FROM must be a whole number of seconds from 1 to 9999"
    FETCH_DEADLINE=$(( STALL_SECONDS * 3 ))
    command -v timeout >/dev/null 2>&1 \
        || die "timeout (GNU coreutils) is missing, so a stalled fetch could hold the lock; install coreutils or put timeout on PATH"
fi

# One run at a time: flock when the system has it, else an atomic mkdir with a pid file.
STEP=""
ARMED=0
LOCK_DIR=""
CHILD=""
CHILD_GROUP=0
SETSID=""
command -v setsid >/dev/null 2>&1 && [ -z "${PLATFORM_TEST_NO_SETSID:-}" ] && SETSID="setsid"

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
    # Stop our own child (pip, flask or the backup) with everything it started, keep the latch,
    # exit 1. The child leads its own process group (setsid), so only that group is signalled,
    # and only after checking that the group id really is our child's pid.
    if [ -n "$CHILD" ]; then
        if [ "$CHILD_GROUP" = "1" ] && [ "$(ps -o pgid= -p "$CHILD" 2>/dev/null | tr -d ' ')" = "$CHILD" ]; then
            kill -TERM -- "-$CHILD" 2>/dev/null || true
        else
            kill -TERM "$CHILD" 2>/dev/null || true
        fi
    fi
    exit 1
}
trap on_exit EXIT
trap on_signal TERM INT HUP

# Run one step's command in the background so a signal is handled at once, with the lock fd
# closed so an orphaned child can never hold the lock.
run_child() {
    local rc=0
    # setsid (without --fork) execs in place, so $! leads the new process group.
    ( cd "$TARGET" && exec $SETSID "$@" ) >> "$LOG_FILE" 2>&1 9>&- &
    CHILD=$!
    [ -z "$SETSID" ] || CHILD_GROUP=1
    wait "$CHILD" || rc=$?
    CHILD=""
    CHILD_GROUP=0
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
        # Two runs can both see the same dead pid. Move the stale dir aside atomically (only one
        # mv can win), check it is still the dead run's lock, and only then delete it. If another
        # run already replaced it, give it back and stand down; never rm a lock we did not check.
        stale="$DATA_DIR/update.lock.d.stale.$$"
        if ! mv -T "$DATA_DIR/update.lock.d" "$stale" 2>/dev/null; then
            log "another update is running (lock just changed hands); nothing to do"
            exit 0
        fi
        if [ "$(cat "$stale/pid" 2>/dev/null || true)" != "$old_pid" ]; then
            mv -n -T "$stale" "$DATA_DIR/update.lock.d" 2>/dev/null || true  # never over a newer lock
            log "another update is running (lock just changed hands); nothing to do"
            exit 0
        fi
        rm -rf "$stale"
        if ! mkdir "$DATA_DIR/update.lock.d" 2>/dev/null; then
            log "another update is running (lock just changed hands); nothing to do"
            exit 0
        fi
    fi
    LOCK_DIR="$DATA_DIR/update.lock.d"
    printf '%s\n' "$$" > "$LOCK_DIR/pid"
fi

# We hold the lock, so a latch on disk belongs to a run that failed or was killed.
if [ -e "$FAILED_FILE" ] || [ -L "$FAILED_FILE" ]; then
    die "an earlier run failed ($(tr '\n' ' ' < "$FAILED_FILE" 2>/dev/null)); check update.log, fix it, then delete $FAILED_FILE"
fi

# A fetch left behind by a run that was SIGKILLed (which no trap can catch) may still be
# writing to the cache. It never holds the lock (fd 9 is closed for it), so stop it here, under
# the lock, before anything reads or fetches into the cache. The record holds the fetch group's
# leader pid and its start time: a live pid with another start time is a reused pid and is never
# signalled; a gone leader whose group still exists is that same orphaned group (a pgid is not
# reused while the group exists). Then git lock files it may have left are removed.
# The start time is the kernel's "time since boot" from /proc/<pid>/stat (field 22), never
# ps -o lstart, which prints local time and so changes with TZ or locale between cron and a
# login shell (Reviewer Medium on adb93ab). Without /proc it falls back to ps with TZ and the
# locale pinned. It prints nothing for a pid that is gone.
proc_start() {
    local stat
    if [ -r /proc/self/stat ]; then
        stat="$(cat "/proc/$1/stat" 2>/dev/null)" || return 0
        stat="${stat##*) }"  # drop "pid (comm) ", comm may hold spaces or parens
        set -f; set -- $stat; set +f
        [ -z "${20:-}" ] || printf 'boot:%s' "${20}"
    else
        TZ=UTC LC_ALL=C ps -o lstart= -p "$1" 2>/dev/null | sed 's/^ *//; s/ *$//; s/^./utc:&/' || true
    fi
    return 0
}

# The kernel's id for this boot. Field 22 counts from boot, so a record from before a reboot
# could match a new process; a record with another boot id is stale (its processes died with
# the reboot) and nothing is signalled (Handoff, adb93ab review).
boot_id() { cat /proc/sys/kernel/random/boot_id 2>/dev/null || true; }

FETCH_REC="$DATA_DIR/update.fetch"
if [ -e "$FETCH_REC" ] || [ -L "$FETCH_REC" ]; then
    rec_pid=""; rec_start=""; rec_boot=""
    read -r rec_pid rec_start rec_boot < "$FETCH_REC" 2>/dev/null || true
    if [[ "$rec_pid" =~ ^[123456789][0123456789]*$ ]] && [ "$rec_boot" = "$(boot_id)" ]; then
        now_start="$(proc_start "$rec_pid")"
        if [ -z "$now_start" ] || [ "$now_start" = "$rec_start" ]; then
            # Check again right before signalling, so a pid reused in between is never hit.
            if kill -0 -- "-$rec_pid" 2>/dev/null && [ "$(proc_start "$rec_pid")" = "$now_start" ]; then
                kill -KILL -- "-$rec_pid" 2>/dev/null || true
                for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
                    kill -0 -- "-$rec_pid" 2>/dev/null || break
                    sleep 0.5
                done
                kill -0 -- "-$rec_pid" 2>/dev/null \
                    && die "an orphaned fetch (process group $rec_pid) from an earlier killed run is still running and would not stop"
                log "stopped an orphaned fetch (process group $rec_pid) left by an earlier killed run"
            fi
        fi
    fi
    if [ -d "$CACHE" ]; then
        find "$CACHE" -maxdepth 1 -name '*.lock' -type f -exec rm -f {} + 2>/dev/null || true
        [ ! -d "$CACHE/refs" ] || find "$CACHE/refs" -name '*.lock' -type f -exec rm -f {} + 2>/dev/null || true
    fi
    rm -f "$FETCH_REC"
fi

# One resolver for the database, used by the backup and by the rollback check, reading
# DATABASE_URL from the dotenv result above (never the inherited environment). Once a release is
# live the line is required: without it the app would fall back to a database inside the release
# folder, which update.sh cannot back up. Before the first install, no line means the default
# SQLite file. Sets DB_KIND (sqlite or postgres) and DB_TARGET (path or URL).
resolve_db() {
    DB_KIND="sqlite"; DB_TARGET="$DB_FILE"
    local value rc=0
    if [ "$FIRST_INSTALL" = "0" ] && [ "$SETTINGS_BY" != "dotenv" ]; then
        [ -x "$VENV/bin/python" ] || die "virtualenv $VENV is missing python, pip or flask"
        die "$VENV/bin/python cannot import python-dotenv, so update.sh cannot read $ENV_FILE_PATH the way the app does"
    fi
    value="$(setting DATABASE_URL)" || rc=$?
    if [ "$rc" -eq 3 ]; then
        [ "$FIRST_INSTALL" = "1" ] \
            || die "DATABASE_URL is not set in $ENV_FILE_PATH; add DATABASE_URL=sqlite:////home/<user>/platform-data/platform.db (without it the app uses a database inside the release folder)"
        return 0
    fi
    [ "$rc" -eq 0 ] || exit 1
    case "$value" in
        sqlite:////*\?*|sqlite:////*[[:space:]]*)
            die "DATABASE_URL in $ENV_FILE_PATH is malformed: a SQLite URL takes a plain absolute path, no query and no spaces" ;;
        sqlite:////*)
            DB_KIND="sqlite"; DB_TARGET="${value#sqlite:///}" ;;
        postgres://*)
            die "DATABASE_URL in $ENV_FILE_PATH starts with postgres://; write postgresql:// instead" ;;
        postgresql://?*|postgresql+psycopg://?*)
            DB_KIND="postgres"; DB_TARGET="$value" ;;
        "")
            die "DATABASE_URL in $ENV_FILE_PATH is empty; set a full URL" ;;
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
    if con.execute(text("SHOW transaction_read_only")).scalar() != "on":
        sys.exit(6)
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
        6) die "rollback refused: the database session was writable during the read only check" ;;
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

# A server that stops sending must fail the fetch, not hold the lock forever: git gives up when
# fewer than 1 byte/s arrives for STALL_SECONDS (curl's low speed limit, which also covers
# waiting for the first HTTP byte). That limit does not cover a TLS handshake that never
# finishes or a server that trickles bytes, so timeout stops the whole fetch after
# FETCH_DEADLINE seconds (TERM, then KILL 10 seconds later). stdin is /dev/null so nothing can
# ever wait on a prompt.
#
# Like run_child: the fetch runs in the background in its own process group (setsid), with the
# lock fd 9 closed, and the script waits, so TERM, INT or HUP reach on_signal at once and it
# stops the whole group. Before it starts, the subshell records its own pid (which setsid and
# timeout keep through exec) and start time in FETCH_REC, so a SIGKILLed run's orphan can be
# found and stopped by the next run (above). The record is removed only after a clean fetch.
# stdout goes to the log and stderr to FETCH_ERR, so an orphan never holds cron's pipes either.
git_remote() {
    local rc=0
    # No stored credential helpers, no prompts, no tracing; the token reaches git only via askpass.
    (
        # Read $BASHPID here, once: inside $(...) it would be the command substitution's own pid,
        # whose start ticks can differ from the leader's (Reviewer Medium on ddab073).
        me=$BASHPID
        printf '%s %s %s\n' "$me" "$(proc_start "$me")" "$(boot_id)" \
            > "$FETCH_REC" || exit 1
        exec $SETSID timeout -k 10 "$FETCH_DEADLINE" \
            env -u GIT_TRACE -u GIT_TRACE_CURL -u GIT_CURL_VERBOSE -u GIT_TRACE_PACKET \
            DH_UPDATE_ASKPASS=1 DH_UPDATE_TOKEN_FILE="$TOKEN_FILE" GIT_ASKPASS="$SELF" \
            GIT_TERMINAL_PROMPT=0 GIT_CONFIG_NOSYSTEM=1 \
            git -c credential.helper= -c core.askPass="$SELF" -c gc.auto=0 -c maintenance.auto=false \
            -c http.lowSpeedLimit=1 -c http.lowSpeedTime="$STALL_SECONDS" -C "$CACHE" "$@"
    ) </dev/null >> "$LOG_FILE" 9>&- &
    CHILD=$!
    [ -z "$SETSID" ] || CHILD_GROUP=1
    wait "$CHILD" || rc=$?
    CHILD=""
    CHILD_GROUP=0
    [ "$rc" -ne 0 ] || rm -f "$FETCH_REC"
    return "$rc"
}

[ -d "$CACHE" ] || git init -q --bare "$CACHE"

# Fetch only main from the remote. A failed fetch is not latched (GitHub may just be down).
FETCH_ERR="$DATA_DIR/.update-fetch.err"
rc=0
git_remote fetch -q --no-tags "$REPO_URL" "+refs/heads/main:refs/remotes/deploy/main" 2>"$FETCH_ERR" || rc=$?
if [ "$rc" -ne 0 ]; then
    while IFS= read -r l; do log "  git: $l"; done < <(head -n 5 "$FETCH_ERR")
    rm -f "$FETCH_ERR"
    case "$rc" in
        124|137) die "could not fetch main from $REPO_URL: the fetch did not finish within $FETCH_DEADLINE seconds (3 x PLATFORM_GIT_STALL_SECONDS), so it was stopped" ;;
    esac
    die "could not fetch main from $REPO_URL"
fi
rm -f "$FETCH_ERR"
MAIN_SHA="$(git -C "$CACHE" rev-parse --verify refs/remotes/deploy/main)"
if [ "$FOLLOW" = "1" ]; then
    WANT="$MAIN_SHA"; TARGET="$RELEASES/$WANT"
    [[ "$WANT" =~ ^[0-9a-f]{40}$ ]] || die "fetched main $WANT is not a full 40 character SHA"
fi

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
NOW_FIRST=0
if [ ! -e "$CURRENT" ] && [ ! -L "$CURRENT" ]; then
    NOW_FIRST=1
fi
[ "$NOW_FIRST" = "$FIRST_INSTALL" ] || die "$CURRENT appeared or vanished while update.sh started; run it again"
# Preconditions, checked before anything changes so a missing file never latches.
if [ "$FIRST_INSTALL" = "0" ]; then
    [ -x "$VENV/bin/pip" ] && [ -x "$VENV/bin/flask" ] || die "virtualenv $VENV is missing pip or flask"
    [ ! -e "$TARGET/.env" ] || die "$TARGET/.env exists; the app would load it before $ENV_FILE_PATH"
fi
resolve_db
# Never migrate without a backup: a live site's SQLite file must exist where DATABASE_URL says.
if [ "$FIRST_INSTALL" = "0" ] && [ "$DB_KIND" = "sqlite" ] && [ ! -f "$DB_TARGET" ]; then
    die "the database $DB_TARGET (from DATABASE_URL in $ENV_FILE_PATH) does not exist, so there is nothing to back up; refusing to migrate"
fi

# From here on the latch is on disk until full success.
arm backup

# Back up the database before anything touches it.
if [ "$DB_KIND" = "postgres" ]; then
    shout "DATABASE_URL is Postgres: update.sh backs up SQLite only; take a pg_dump yourself before pinning a new SHA"
elif [ "$FIRST_INSTALL" = "0" ] && [ ! -f "$DB_TARGET" ]; then
    die "the database $DB_TARGET vanished before the backup"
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
