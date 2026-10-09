#!/usr/bin/env bash
# Serial STRICT gate for one branch (or main), with logs a script can check.
# Spec: docs/specs/auto-merge-reviewed.md
#
# Usage: scripts/strict_run.sh <branch-or-main> [--merge] [--waiting "<who is waiting>"]
#
# 1. Creates (or reuses) a detached checkout $WORKTREES_DIR/strict-<shortsha> at the tip,
#    with .venv and .env.postgres symlinked to the main checkout.
# 2. Runs `STRICT=1 make check` (SQLite) then `ENV_FILE=.env.postgres STRICT=1 make check`,
#    one after the other, into $PROOF_DIR/<name>-strict-sqlite.log and -pg.log.
#    <name> is the branch with "/" mapped to "__"; for main it is main-<shortsha>.
#    Log layout: line 1 "branch <branch> tip <full sha> start <date -Iseconds>",
#    line 2 "cmd: ...", optional "waiting on this: ...", output, last line "exit N end <date>".
#    If SQLite fails, the Postgres run is skipped and its log says so (same exit code).
# 3. With --merge (branches only), when both runs exit 0 it calls merge_reviewed.sh.
# 4. Red main hold: when a `main` run ends non-zero (SQLite or PG), it appends one line
#    "red main <full sha>: <failing log>, <date -Iseconds>; clear by hand after fix"
#    to $STATUS_DIR/HOLD_MERGES (created if missing, never overwritten), so
#    merge_reviewed.sh refuses to stack branches on a broken main. A person clears it.
#
# Exit code: the first failing run's code, else merge_reviewed.sh's code with --merge, else 0.
set -uo pipefail

REPO="${HELLO_DB_REPO:-/workspace/hello-db}"
STATUS_DIR="${STATUS_DIR:-/workspace/hello-db-status}"
PROOF_DIR="${PROOF_DIR:-$STATUS_DIR/proof}"
WORKTREES_DIR="${WORKTREES_DIR:-/workspace/worktrees}"
HERE="$(cd "$(dirname "$0")" && pwd)"
MERGE_SCRIPT="${MERGE_SCRIPT:-$HERE/merge_reviewed.sh}"

usage() { echo "usage: $0 <branch-or-main> [--merge] [--waiting \"text\"]" >&2; exit 2; }

BRANCH=""; MERGE=0; WAITING=""
while [ $# -gt 0 ]; do
  case "$1" in
    --merge) MERGE=1 ;;
    --waiting) [ $# -ge 2 ] || usage; WAITING="$2"; shift ;;
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    -*) usage ;;
    *) [ -z "$BRANCH" ] || usage; BRANCH="$1" ;;
  esac
  shift
done
[ -n "$BRANCH" ] || usage
if [ "$MERGE" = 1 ] && [ "$BRANCH" = main ]; then echo "strict_run: --merge is for branches, not main" >&2; exit 2; fi

TIP=$(git -C "$REPO" rev-parse --verify -q "refs/heads/$BRANCH^{commit}") \
  || { echo "strict_run: branch $BRANCH not found in $REPO" >&2; exit 2; }
SHORT=${TIP:0:7}
if [ "$BRANCH" = main ]; then NAME="main-$SHORT"; else NAME="${BRANCH//\//__}"; fi
if [ "$MERGE" = 1 ] && [ -z "$WAITING" ]; then WAITING="merge_reviewed.sh auto-merge on exit 0"; fi

CHECKOUT="$WORKTREES_DIR/strict-$SHORT"
if git -C "$REPO" worktree list --porcelain | grep -xF "worktree $CHECKOUT" >/dev/null; then
  have=$(git -C "$CHECKOUT" rev-parse HEAD)
  if [ "$have" != "$TIP" ] || git -C "$CHECKOUT" symbolic-ref -q HEAD >/dev/null; then
    echo "strict_run: $CHECKOUT exists but is not a detached checkout of $TIP; not touching it" >&2; exit 2
  fi
elif [ -e "$CHECKOUT" ]; then
  echo "strict_run: $CHECKOUT exists and is not a worktree; not touching it" >&2; exit 2
else
  git -C "$REPO" worktree add --detach "$CHECKOUT" "$TIP" >/dev/null || exit 2
fi
for l in .venv .env.postgres; do
  [ -e "$CHECKOUT/$l" ] || [ -L "$CHECKOUT/$l" ] || ln -s "$REPO/$l" "$CHECKOUT/$l"
done

mkdir -p "$PROOF_DIR"
header() {  # header <log> <cmd>
  {
    echo "branch $BRANCH tip $TIP start $(date -Iseconds)"
    echo "cmd: $2"
    [ -z "$WAITING" ] || echo "waiting on this: $WAITING"
  } > "$1"
}

run() {  # run <kind> <cmd text> <command...>
  local kind=$1 text=$2 log rc; shift 2
  log="$PROOF_DIR/$NAME-strict-$kind.log"
  header "$log" "$text"
  echo "strict_run: $kind started, log $log"
  (cd "$CHECKOUT" && "$@") >> "$log" 2>&1
  rc=$?
  echo "exit $rc end $(date -Iseconds)" >> "$log"
  echo "strict_run: $kind exit $rc"
  return $rc
}

hold_red_main() {  # hold_red_main <failing log>; main runs only, appends, never overwrites
  [ "$BRANCH" = main ] || return 0
  local hold="$STATUS_DIR/HOLD_MERGES"
  mkdir -p "$STATUS_DIR"
  # keep an existing reason on its own line if it lacks a trailing newline
  if [ -s "$hold" ] && [ -n "$(tail -c 1 "$hold")" ]; then echo >> "$hold"; fi
  echo "red main $TIP: $1, $(date -Iseconds); clear by hand after fix" >> "$hold"
  echo "strict_run: main $SHORT is red; wrote merge hold $hold" >&2
}

run sqlite "STRICT=1 make check" env -u ENV_FILE STRICT=1 make check
rc=$?
if [ "$rc" != 0 ]; then
  pglog="$PROOF_DIR/$NAME-strict-pg.log"
  header "$pglog" "ENV_FILE=.env.postgres STRICT=1 make check"
  { echo "not run: the SQLite STRICT run failed (exit $rc), see $NAME-strict-sqlite.log"
    echo "exit $rc end $(date -Iseconds)"; } >> "$pglog"
  hold_red_main "$PROOF_DIR/$NAME-strict-sqlite.log"
  exit "$rc"
fi
run pg "ENV_FILE=.env.postgres STRICT=1 make check" env ENV_FILE=.env.postgres STRICT=1 make check
rc=$?
if [ "$rc" != 0 ]; then
  hold_red_main "$PROOF_DIR/$NAME-strict-pg.log"
  exit "$rc"
fi

if [ "$MERGE" = 1 ]; then
  cd "$REPO" || exit 1   # leave the STRICT checkout so cleanup can remove it
  "$MERGE_SCRIPT" "$BRANCH"
  exit $?
fi
exit 0
