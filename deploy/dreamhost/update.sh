#!/usr/bin/env bash
# Pull one reviewed Platform Base commit onto DreamHost shared hosting over HTTPS.
#
# Runs on the server as the site's shell user (no root). Danny runs it once by hand, then a
# DreamHost cron job runs it every 15 minutes. See docs/deploy-dreamhost.md, step 4 and Install.
#
#   update.sh [SHA]
#
# Which commit: the SHA argument if given, else the SHA in ~/platform-data/deploy-sha. That pin
# file is the approval step: Danny writes the reviewed SHA into it, and cron only redeploys
# that SHA. There is no fallback to the tip of main: with no argument and no pin the script
# prints "no pin, nothing deployed", changes nothing (no fetch, no lock, no symlink) and exits 1.
# The pin file must be a regular file owned by this user and not writable by group or others.
# The commit must be a full 40 character SHA that is on the fetched main branch. Only
# refs/heads/main is fetched, never another branch.
#
# The read-only token (a GitHub fine-grained token, Contents: Read, for the private repo
# dgabriner/platform-base-releases) lives in ~/platform-data/github-token (Danny creates it;
# agents never hold it). The file must be a regular file owned by this user with mode 600. Git reads it
# through GIT_ASKPASS (this same script), so the token never appears in argv, the environment,
# the remote URL, process listings, or the log.
#
# Layout: ~/releases/<sha> holds a git archive of the commit, ~/platform-base is a symlink to
# the live release, swapped atomically. Before the swap the database is backed up, requirements
# are installed and migrations run. A second run at the same SHA does nothing.
set -eu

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
DB_FILE="${PLATFORM_DB_FILE:-$DATA_DIR/platform.db}"
BACKUP_DIR="${PLATFORM_BACKUP_DIR:-$DATA_DIR/backups}"
LOG_FILE="${PLATFORM_LOG_FILE:-$DATA_DIR/update.log}"
RELEASES="${PLATFORM_RELEASES:-$HOME_DIR/releases}"
CURRENT="${PLATFORM_CURRENT:-$HOME_DIR/platform-base}"
CACHE="${PLATFORM_CACHE:-$HOME_DIR/.platform-base-cache.git}"
VENV="${PLATFORM_VENV:-$HOME_DIR/venv-platform}"
WEB_ROOT="${PLATFORM_WEB_ROOT:-$HOME_DIR/platform.sourflour.org}"
REPO_URL="${PLATFORM_REPO_URL:-https://github.com/dgabriner/platform-base-releases.git}"
LOCK_DIR="$DATA_DIR/update.lock"

log() {
    line="$(date -u +%Y-%m-%dT%H:%M:%SZ) update.sh: $*"
    printf '%s\n' "$line"
    printf '%s\n' "$line" >> "$LOG_FILE" 2>/dev/null || true
}

die() {
    log "REFUSED: $*"
    exit 1
}

[ -d "$DATA_DIR" ] || { printf 'update.sh: REFUSED: %s does not exist\n' "$DATA_DIR" >&2; exit 1; }

# Which SHA, decided before anything is fetched, locked or linked.
if [ "$#" -ge 1 ]; then
    WANT="$1"; SOURCE="argument"
elif [ -e "$PIN_FILE" ] || [ -L "$PIN_FILE" ]; then
    [ ! -L "$PIN_FILE" ] || die "pin file $PIN_FILE is a symlink"
    [ -f "$PIN_FILE" ] || die "pin file $PIN_FILE is not a regular file"
    [ "$(stat -c %u "$PIN_FILE")" = "$(id -u)" ] || die "pin file $PIN_FILE is not owned by this user"
    pin_mode="$(stat -c %a "$PIN_FILE")"
    [ $(( 0$pin_mode & 022 )) -eq 0 ] || die "pin file $PIN_FILE is writable by group or others; run chmod 600 on it"
    WANT="$(head -n 1 "$PIN_FILE" | tr -d ' \r\n')"; SOURCE="$PIN_FILE"
else
    printf 'no pin, nothing deployed\n'
    printf '%s update.sh: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "no pin, nothing deployed" >> "$LOG_FILE" 2>/dev/null || true
    exit 1
fi
printf '%s' "$WANT" | grep -Eq '^[0-9a-f]{40}$' || die "SHA from $SOURCE must be a full 40 character lowercase SHA"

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

# One run at a time. mkdir is atomic; a lock left by a dead run is cleared.
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
    old_pid="$(cat "$LOCK_DIR/pid" 2>/dev/null || true)"
    if [ -n "$old_pid" ] && kill -0 "$old_pid" 2>/dev/null; then
        log "another update is running (pid $old_pid); nothing to do"
        exit 0
    fi
    rm -rf "$LOCK_DIR"
    mkdir "$LOCK_DIR" || die "could not take the lock $LOCK_DIR"
fi
printf '%s\n' "$$" > "$LOCK_DIR/pid"
trap 'rm -rf "$LOCK_DIR" "${TMP_RELEASE:-}" "${TMP_LINK:-}"' EXIT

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

# Fetch only main from the remote.
if ! git_remote fetch -q --no-tags "$REPO_URL" "+refs/heads/main:refs/remotes/deploy/main" 2>"$LOCK_DIR/fetch.err"; then
    sed 's/^/  git: /' "$LOCK_DIR/fetch.err" | head -n 5 | while IFS= read -r l; do log "$l"; done
    die "could not fetch main from $REPO_URL"
fi
MAIN_SHA="$(git -C "$CACHE" rev-parse --verify refs/remotes/deploy/main)"

GOT="$(git -C "$CACHE" rev-parse --verify -q "$WANT^{commit}" 2>/dev/null || true)"
[ "$GOT" = "$WANT" ] || die "commit $WANT (from $SOURCE) was not found in the fetched main"
git -C "$CACHE" merge-base --is-ancestor "$WANT" "$MAIN_SHA" || die "commit $WANT is not on main ($MAIN_SHA)"

TARGET="$RELEASES/$WANT"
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
    git -C "$CACHE" archive --format=tar "$WANT" | tar -x -C "$TMP_RELEASE"
    printf '%s\n' "$WANT" > "$TMP_RELEASE/.release-sha"
    mv "$TMP_RELEASE" "$TARGET"
    TMP_RELEASE=""
fi
[ "$(cat "$TARGET/.release-sha")" = "$WANT" ] || die "$TARGET/.release-sha does not match $WANT"

PREVIOUS="$(readlink "$CURRENT" 2>/dev/null || true)"

# Back up the database before anything touches it.
if [ -f "$DB_FILE" ]; then
    mkdir -p "$BACKUP_DIR"
    stamp="$(date -u +%Y%m%d%H%M%S)"
    backup="$BACKUP_DIR/platform-$stamp-before-$(printf '%s' "$WANT" | cut -c1-12).db"
    if [ -x "$VENV/bin/python" ]; then
        # SQLite online backup, safe while the site is serving.
        "$VENV/bin/python" -c 'import sqlite3, sys
src = sqlite3.connect(sys.argv[1]); dst = sqlite3.connect(sys.argv[2])
src.backup(dst); dst.close(); src.close()' "$DB_FILE" "$backup" || die "database backup failed"
    else
        cp -p "$DB_FILE" "$backup" || die "database backup failed"
    fi
    chmod 600 "$backup"
    log "backed up $DB_FILE to $backup"
fi

# Install requirements and migrate, unless this is the first install (no settings file yet).
if [ -f "$ENV_FILE_PATH" ]; then
    [ -x "$VENV/bin/pip" ] && [ -x "$VENV/bin/flask" ] || die "virtualenv $VENV is missing pip or flask"
    (cd "$TARGET" && "$VENV/bin/pip" install -q -r requirements.txt \
        && "$VENV/bin/pip" install -q --require-hashes -r deploy/dreamhost/requirements-dreamhost.txt) \
        || die "pip install failed for $WANT; the live release is unchanged"
    (cd "$TARGET" && ENV_FILE="$ENV_FILE_PATH" "$VENV/bin/flask" --app wsgi db upgrade) \
        || die "db upgrade failed for $WANT; the live release is unchanged, restore the backup if needed"
else
    log "first install: $ENV_FILE_PATH not found, skipping pip and db upgrade (finish the Install steps, then run again)"
fi

# Atomic swap: make a new link, then rename it over the old one.
TMP_LINK="$HOME_DIR/.platform-base-link-$$"
ln -s "$TARGET" "$TMP_LINK"
mv -T "$TMP_LINK" "$CURRENT"
TMP_LINK=""

if [ -f "$WEB_ROOT/dispatch.fcgi" ]; then
    touch "$WEB_ROOT/dispatch.fcgi"
fi
log "switched to $WANT (from $SOURCE; previous ${PREVIOUS:-none})"
