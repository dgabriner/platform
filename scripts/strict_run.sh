#!/usr/bin/env bash
# Serial STRICT gate for one branch (or main), with logs a script can check.
# Spec: docs/specs/auto-merge-reviewed.md
#
# Usage: scripts/strict_run.sh <branch-or-main> [--merge] [--waiting "<who is waiting>"]
#
# 1. Creates (or reuses) a detached checkout $WORKTREES_DIR/strict-<shortsha> at the tip,
#    with .venv and .env.postgres symlinked to the main checkout.
# 2. Preflight, seconds long, in the STRICT checkout: scripts/lessons_index.py and the hooks test
#    (.cursor/hooks/test_guard.py, what `make hooks-test` runs, called directly, not via make).
#    Log $PROOF_DIR/<name>-strict-preflight.log. If either fails it prints the reason, writes
#    "not run: preflight failed" into both STRICT logs and exits non-zero without the long runs.
#    Then it runs `STRICT=1 make check PG_IN_CHECK=0` (all gates, suite on SQLite) then
#    `ENV_FILE=.env.postgres STRICT=1 make check-pg` (suite on Postgres), one after the other:
#    exactly one full SQLite and one full Postgres suite per gate (was 1 SQLite + 3 Postgres).
#    A branch whose Makefile lacks check-pg gets the old `ENV_FILE=.env.postgres STRICT=1 make check`.
#    A missing .env.postgres still fails under STRICT=1. Logs: $PROOF_DIR/<name>-strict-sqlite.log and -pg.log.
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
# 5. Results line: every run that got as far as resolving the tip appends exactly one line to
#    $RESULTS_LOG (default $PROOF_DIR/merge-results.log, same file and date -Iseconds format as
#    merge_reviewed.sh): "<iso> <branch> <full sha> STRICT-ONLY PASS" or "... STRICT-ONLY FAILED
#    <preflight|sqlite rc=N|pg rc=N|setup>". With --merge a green run writes no STRICT line,
#    since merge_reviewed.sh writes its own; a red one writes the FAILED line.
#
# Exit code: the first failing run's code, else merge_reviewed.sh's code with --merge, else 0.
set -uo pipefail

REPO="${HELLO_DB_REPO:-/workspace/hello-db}"
STATUS_DIR="${STATUS_DIR:-/workspace/hello-db-status}"
PROOF_DIR="${PROOF_DIR:-$STATUS_DIR/proof}"
WORKTREES_DIR="${WORKTREES_DIR:-/workspace/worktrees}"
HERE="$(cd "$(dirname "$0")" && pwd)"
MERGE_SCRIPT="${MERGE_SCRIPT:-$HERE/merge_reviewed.sh}"
RESULTS_LOG="${RESULTS_LOG:-$PROOF_DIR/merge-results.log}"
PREFLIGHT_TIMEOUT="${PREFLIGHT_TIMEOUT:-120}"

usage() { echo "usage: $0 <branch-or-main> [--merge] [--waiting \"text\"]" >&2; exit 2; }

BRANCH=""; MERGE=0; WAITING=""
while [ $# -gt 0 ]; do
  case "$1" in
    --merge) MERGE=1 ;;
    --waiting) [ $# -ge 2 ] || usage; WAITING="$2"; shift ;;
    -h|--help) sed -n '2,32p' "$0"; exit 0 ;;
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

result() {  # result PASS|FAILED [detail]: the one results line for this run
  local line
  line="$(date -Iseconds) $BRANCH $TIP STRICT-ONLY $1${2:+ $2}"
  mkdir -p "$(dirname "$RESULTS_LOG")"
  echo "$line" >> "$RESULTS_LOG"
  echo "strict_run: $line"
}
setup_fail() { echo "strict_run: $1" >&2; result FAILED setup; exit 2; }

CHECKOUT="$WORKTREES_DIR/strict-$SHORT"
if git -C "$REPO" worktree list --porcelain | grep -xF "worktree $CHECKOUT" >/dev/null; then
  have=$(git -C "$CHECKOUT" rev-parse HEAD)
  if [ "$have" != "$TIP" ] || git -C "$CHECKOUT" symbolic-ref -q HEAD >/dev/null; then
    setup_fail "$CHECKOUT exists but is not a detached checkout of $TIP; not touching it"
  fi
elif [ -e "$CHECKOUT" ]; then
  setup_fail "$CHECKOUT exists and is not a worktree; not touching it"
else
  git -C "$REPO" worktree add --detach "$CHECKOUT" "$TIP" >/dev/null || setup_fail "could not add worktree $CHECKOUT"
fi
for l in .venv .env.postgres; do
  [ -e "$CHECKOUT/$l" ] || [ -L "$CHECKOUT/$l" ] || ln -s "$REPO/$l" "$CHECKOUT/$l"
done
STRICT_PY="${STRICT_PY:-$CHECKOUT/.venv/bin/python}"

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

not_run() {  # not_run <kind> <cmd text> <reason> <rc>: a log that says this run never started
  local log="$PROOF_DIR/$NAME-strict-$1.log"
  header "$log" "$2"
  { echo "not run: $3"; echo "exit $4 end $(date -Iseconds)"; } >> "$log"
}

SQLITE_CMD="STRICT=1 make check PG_IN_CHECK=0"
# Older branches (not yet merged with main) have no check-pg target: fall back to the old PG run.
# Probe reads make's rule database only: -p prints it, -n with a no-op probe goal runs no gate
# recipe, so a missing .env.postgres can never be misread as "no target". The whole output is
# captured first (no pipe into grep -q, which hit SIGPIPE under pipefail), make's rc is checked on
# its own, and check-pg must be a real rule with a recipe line, not just a .PHONY name.
PG_DB=$(cd "$CHECKOUT" && make --no-print-directory --eval='.strict-run-probe: ; @:' -pn .strict-run-probe 2>/dev/null)
PG_PROBE_RC=$?
PG_HAS_RULE=$(awk '/^check-pg:/ {t=1; next} t && /^$/ {t=0} t && /^\t/ {f=1} END {print f ? 1 : 0}' <<<"$PG_DB")
unset PG_DB
if [ "$PG_PROBE_RC" = 0 ] && [ "$PG_HAS_RULE" = 1 ]; then
  PG_ARGS=(check-pg)
  PG_CMD="ENV_FILE=.env.postgres STRICT=1 make check-pg (path: check-pg target)"
else
  PG_ARGS=(check)
  PG_CMD="ENV_FILE=.env.postgres STRICT=1 make check (path: fallback, no check-pg rule in this Makefile, probe rc=$PG_PROBE_RC)"
fi

# Preflight: the seconds-long gates first, so a lesson-format slip fails in seconds, not hours.
preflight() {
  local log="$PROOF_DIR/$NAME-strict-preflight.log" rc=0 step lim=()
  command -v timeout >/dev/null 2>&1 && lim=(timeout "$PREFLIGHT_TIMEOUT")
  header "$log" "preflight: scripts/lessons_index.py; .cursor/hooks/test_guard.py"
  echo "strict_run: preflight started, log $log"
  for step in scripts/lessons_index.py .cursor/hooks/test_guard.py; do
    echo "== $step" >> "$log"
    (cd "$CHECKOUT" && "${lim[@]}" "$STRICT_PY" "$step") >> "$log" 2>&1
    rc=$?
    if [ "$rc" != 0 ]; then
      echo "preflight FAILED: $step exit $rc" >> "$log"
      echo "exit $rc end $(date -Iseconds)" >> "$log"
      echo "strict_run: preflight FAILED: $step exit $rc, see $log" >&2
      tail -n 5 "$log" | sed 's/^/strict_run:   /' >&2
      return "$rc"
    fi
  done
  echo "exit 0 end $(date -Iseconds)" >> "$log"
  echo "strict_run: preflight exit 0"
}

preflight
rc=$?
if [ "$rc" != 0 ]; then
  why="preflight failed (exit $rc), see $NAME-strict-preflight.log"
  not_run sqlite "$SQLITE_CMD" "$why" "$rc"
  not_run pg "$PG_CMD" "$why" "$rc"
  hold_red_main "$PROOF_DIR/$NAME-strict-preflight.log"
  result FAILED preflight
  exit "$rc"
fi

run sqlite "$SQLITE_CMD" env -u ENV_FILE STRICT=1 make check PG_IN_CHECK=0
rc=$?
if [ "$rc" != 0 ]; then
  not_run pg "$PG_CMD" "the SQLite STRICT run failed (exit $rc), see $NAME-strict-sqlite.log" "$rc"
  hold_red_main "$PROOF_DIR/$NAME-strict-sqlite.log"
  result FAILED "sqlite rc=$rc"
  exit "$rc"
fi
run pg "$PG_CMD" env ENV_FILE=.env.postgres STRICT=1 make "${PG_ARGS[@]}"
rc=$?
if [ "$rc" != 0 ]; then
  hold_red_main "$PROOF_DIR/$NAME-strict-pg.log"
  result FAILED "pg rc=$rc"
  exit "$rc"
fi

if [ "$MERGE" = 1 ]; then
  cd "$REPO" || exit 1   # leave the STRICT checkout so cleanup can remove it
  "$MERGE_SCRIPT" "$BRANCH"   # writes its own results line
  exit $?
fi
result PASS
exit 0
