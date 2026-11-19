#!/usr/bin/env bash
# Guarded auto-merge of a reviewed branch into local main. Spec: docs/specs/auto-merge-reviewed.md
#
# Usage: scripts/merge_reviewed.sh [--dry-run] <branch>
#
# Merges <branch> into main with --no-ff ONLY when every check holds:
#   1. Reviewer pass file $REVIEWS_DIR/<safe>@<full tip sha>.pass exists
#   2. its first line is the full SHA of the branch tip right now
#   3. both STRICT logs ($PROOF_DIR/<safe>-strict-{sqlite,pg}.log) name this branch and
#      tip in their header, ran STRICT=1, and end in "exit 0 end"
#   4. $STATUS_DIR/HOLD_MERGES does not exist (Prime sets it during Origin syncs;
#      strict_run.sh main appends a "red main" line when main's STRICT fails)
#   5. the main checkout is on main, has no tracked changes and no merge in progress,
#      the branch is not already merged, and `git merge-tree --write-tree` is clean
# backup/* and eval/* branches are always refused (never merged, never cleaned up).
# <safe> is the branch name with every "/" replaced by "__" (eval/x -> eval__x).
# Otherwise it prints the reasons and exits 1 without merging. Never pushes, never forces.
# Every real outcome appends one line to $RESULTS_LOG. --dry-run runs all checks, prints
# what it would do, and writes nothing.
#
# Exit codes: 0 merged (or dry run would merge), 1 refused or merge failed, 2 usage error.
set -uo pipefail

REPO="${HELLO_DB_REPO:-/workspace/hello-db}"
STATUS_DIR="${STATUS_DIR:-/workspace/hello-db-status}"
PROOF_DIR="${PROOF_DIR:-$STATUS_DIR/proof}"
REVIEWS_DIR="${REVIEWS_DIR:-$PROOF_DIR/reviews}"
WORKTREES_DIR="${WORKTREES_DIR:-/workspace/worktrees}"
RESULTS_LOG="${RESULTS_LOG:-$PROOF_DIR/merge-results.log}"
HOLD_FILE="$STATUS_DIR/HOLD_MERGES"
LOCK_FILE="$STATUS_DIR/.merge_reviewed.lock"

usage() { echo "usage: $0 [--dry-run] <branch>" >&2; exit 2; }

DRY_RUN=0
BRANCH=""
for a in "$@"; do
  case "$a" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    -*) usage ;;
    *) [ -z "$BRANCH" ] || usage; BRANCH="$a" ;;
  esac
done
[ -n "$BRANCH" ] || usage

g() { git -C "$REPO" "$@"; }
safe_name() { printf '%s' "${1//\//__}"; }
one_line() { tr '\n\t' '  ' | sed 's/  */ /g; s/ $//'; }

record() {  # record <sha> <RESULT> <detail>
  local line
  line="$(date -Iseconds) $BRANCH $1 $2 $(printf '%s' "$3" | one_line)"
  if [ "$DRY_RUN" = 1 ]; then
    echo "dry run, not logged: $line"
  else
    mkdir -p "$(dirname "$RESULTS_LOG")"
    echo "$line" >> "$RESULTS_LOG"
    echo "$line"
  fi
}

refuse() {  # refuse <sha> <reason>
  echo "merge_reviewed: NOT merging $BRANCH: $2" >&2
  record "$1" REFUSED "$2"
  exit 1
}

# One merge at a time (a second caller waits up to 10 minutes).
mkdir -p "$STATUS_DIR"
exec 9>"$LOCK_FILE"
if ! flock -w 600 9; then
  refuse "-" "could not take $LOCK_FILE within 10 minutes"
fi

git check-ref-format --branch "$BRANCH" >/dev/null 2>&1 || refuse "-" "not a valid branch name"
[ "$BRANCH" != main ] || refuse "-" "refusing to merge main into itself"
case "$BRANCH" in backup/*|eval/*) refuse "-" "backup/* and eval/* branches are never merged or cleaned up";; esac
TIP=$(g rev-parse --verify -q "refs/heads/$BRANCH^{commit}") || refuse "-" "branch $BRANCH not found in $REPO"
SHORT=${TIP:0:7}
SAFE=$(safe_name "$BRANCH")

reasons=()

# 1 and 2: Reviewer pass file for this exact tip.
PASS="$REVIEWS_DIR/$SAFE@$TIP.pass"
if [ -f "$PASS" ]; then
  first=$(head -n1 "$PASS" | tr -d '[:space:]')
  [ "$first" = "$TIP" ] || reasons+=("pass file $PASS first line is '$first', not the tip $TIP")
else
  others=""
  for f in "$REVIEWS_DIR/$SAFE@"*.pass; do  # newest pass file for an older tip, if any
    if [ -f "$f" ] && { [ -z "$others" ] || [ "$f" -nt "$others" ]; }; then others=$f; fi
  done
  if [ -n "$others" ]; then
    old=${others##*@}; old=${old%.pass}
    reasons+=("Reviewer pass is for ${old:0:7} but the tip is now $SHORT (commit after review?)")
  else
    reasons+=("no Reviewer pass file $PASS")
  fi
fi

# 3: both STRICT logs, same branch and tip, STRICT mode, exit 0.
for kind in sqlite pg; do
  log="$PROOF_DIR/$SAFE-strict-$kind.log"
  if [ ! -f "$log" ]; then reasons+=("missing STRICT log $log"); continue; fi
  header=$(head -n1 "$log")
  cmd=$(sed -n 2p "$log")
  last=$(grep -v '^[[:space:]]*$' "$log" | tail -n1)
  if [[ "$header" =~ ^branch\ ([^ ]+)\ tip\ ([0-9a-f]{40})\ start\ ([^ ]+)$ ]]; then
    [ "${BASH_REMATCH[1]}" = "$BRANCH" ] || reasons+=("$kind log is for branch ${BASH_REMATCH[1]}")
    [ "${BASH_REMATCH[2]}" = "$TIP" ] || reasons+=("$kind log tested ${BASH_REMATCH[2]:0:7}, tip is $SHORT")
  else
    reasons+=("$kind log header is not 'branch <name> tip <full sha> start <time>'")
  fi
  [[ "$cmd" == "cmd: "*"STRICT=1"* ]] || reasons+=("$kind log was not a STRICT=1 run")
  if [ "$kind" = pg ] && [[ "$cmd" != *"ENV_FILE=.env.postgres"* ]]; then
    reasons+=("pg log was not run with ENV_FILE=.env.postgres")
  fi
  # test-pg prints this before the Postgres suite; without it the pg log ran no suite.
  if [ "$kind" = pg ] && ! grep -q '^pytest on Postgres' "$log"; then
    reasons+=("pg log has no 'pytest on Postgres' line (no Postgres suite ran)")
  fi
  [[ "$last" =~ ^exit\ 0\ end\  ]] || reasons+=("$kind log does not end in 'exit 0 end' (last line: ${last:0:80})")
done

# 4: Prime's sync hold.
if [ -e "$HOLD_FILE" ]; then
  reasons+=("HOLD_MERGES is set: $(head -c 200 "$HOLD_FILE" | one_line)")
fi

# 5: main checkout state and a clean merge.
head_ref=$(g symbolic-ref -q HEAD || echo detached)
[ "$head_ref" = refs/heads/main ] || reasons+=("$REPO is on $head_ref, not main")
dirty=$(g status --porcelain --untracked-files=no)
[ -z "$dirty" ] || reasons+=("main checkout has uncommitted changes: $(echo "$dirty" | head -n3 | one_line)")
if g rev-parse -q --verify MERGE_HEAD >/dev/null; then reasons+=("a merge is already in progress in $REPO"); fi
if g merge-base --is-ancestor "$TIP" main; then reasons+=("$SHORT is already on main"); fi
mt_out=$(g merge-tree --write-tree --name-only main "$TIP" 2>&1); mt_rc=$?
if [ "$mt_rc" = 1 ]; then
  reasons+=("merge into main conflicts: $(echo "$mt_out" | sed -n '2,6p' | grep -v '^$' | one_line)")
elif [ "$mt_rc" != 0 ]; then
  reasons+=("git merge-tree failed: $(echo "$mt_out" | head -n2 | one_line)")
fi

if [ ${#reasons[@]} -gt 0 ]; then
  joined=$(printf '%s; ' "${reasons[@]}"); refuse "$TIP" "${joined%; }"
fi

MSG="Merge $BRANCH (reviewed: pass @ $SHORT; auto-merged by merge_reviewed.sh)"
STRICT_WT="$WORKTREES_DIR/strict-$SHORT"

worktree_of_branch() {
  g worktree list --porcelain | awk -v ref="refs/heads/$1" '
    /^worktree /{p=substr($0,10)} $0=="branch " ref {print p}'
}
is_worktree() { g worktree list --porcelain | grep -xF "worktree $1" >/dev/null; }

busy_cwd() {  # prints the first pid whose cwd (readlink /proc/*/cwd) is inside $1
  # find may fail on pids that exit mid-scan or on SIGPIPE; only awk's status counts.
  { find /proc/[0-9]*/cwd -maxdepth 0 -printf '%h\t%l\n' 2>/dev/null || true; } | awk -F'\t' -v d="$1" '
    $2 == d || index($2, d "/") == 1 { sub("/proc/", "", $1); print $1; found=1; exit }
    END { exit !found }'
}

# Remove a worktree only if it is clean apart from the .venv / .env.postgres symlinks and
# no process has it as cwd. Never --force. Prints one short note.
remove_worktree() {
  local wt=$1 label=$2 pid extra links=() targets=() l i
  if ! is_worktree "$wt"; then echo "$label: none"; return 0; fi
  if pid=$(busy_cwd "$wt"); then echo "$label kept (pid $pid has it as cwd)"; return 1; fi
  extra=$(git -C "$wt" status --porcelain --untracked-files=normal | grep -vxE '\?\? (\.venv|\.env\.postgres)')
  if [ -n "$extra" ]; then echo "$label kept (not clean: $(echo "$extra" | head -n2 | one_line))"; return 1; fi
  for l in .venv .env.postgres; do
    if [ -L "$wt/$l" ]; then links+=("$l"); targets+=("$(readlink "$wt/$l")"); rm -- "$wt/$l"; fi
  done
  if g worktree remove "$wt" >/dev/null 2>&1; then echo "$label removed"; return 0; fi
  for i in "${!links[@]}"; do ln -s "${targets[$i]}" "$wt/${links[$i]}"; done
  echo "$label kept (git worktree remove refused)"; return 1
}

BRANCH_WT=$(worktree_of_branch "$BRANCH")

if [ "$DRY_RUN" = 1 ]; then
  echo "dry run: all checks pass for $BRANCH @ $SHORT"
  echo "would run: git -C $REPO merge --no-ff -m \"$MSG\" $TIP"
  echo "would then remove worktree ${BRANCH_WT:-<none>} (if clean and unused), git branch -d $BRANCH, and $STRICT_WT if present"
  record "$TIP" WOULD-MERGE "all checks pass"
  exit 0
fi

# Re-check the hold right before merging (Prime may have set it while we checked).
[ ! -e "$HOLD_FILE" ] || refuse "$TIP" "HOLD_MERGES was set during checks: $(head -c 200 "$HOLD_FILE" | one_line)"

# Merge the reviewed SHA, not the branch name, so a commit landing now cannot sneak in.
if ! out=$(g merge --no-ff -m "$MSG" "$TIP" 2>&1); then
  g rev-parse -q --verify MERGE_HEAD >/dev/null && g merge --abort >/dev/null 2>&1
  echo "merge_reviewed: git merge failed for $BRANCH: $out" >&2
  record "$TIP" FAILED "git merge failed and was aborted: $(echo "$out" | head -n2 | one_line)"
  exit 1
fi
NEW_MAIN=$(g rev-parse main)

notes=()
if [ -n "$BRANCH_WT" ]; then
  notes+=("$(remove_worktree "$BRANCH_WT" "worktree $BRANCH_WT")")
fi
if [ -z "$(worktree_of_branch "$BRANCH")" ]; then
  if g branch -d "$BRANCH" >/dev/null 2>&1; then notes+=("branch deleted"); else notes+=("branch kept (git branch -d refused)"); fi
else
  notes+=("branch kept (still checked out)")
fi
if is_worktree "$STRICT_WT"; then
  notes+=("$(remove_worktree "$STRICT_WT" "strict checkout $STRICT_WT")")
fi
cleanup=$(printf '%s, ' "${notes[@]}")
record "$TIP" MERGED "main $NEW_MAIN; cleanup: ${cleanup%, }"
exit 0
