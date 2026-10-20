# Spec: auto-merge of reviewed, STRICT-green branches

- **Requested by:** Platform Base team (Handoff, Platform Reviewer, Skills, Prime)   **Owner (builder):** Coder
- **App:** core tooling (`scripts/`)
- **Risk tier:** T2 (merge rule change)   **Date:** 2026-10-08
- **Lessons:** `docs/lessons/inbox/2026-10-08-strict-gap-and-merge-timing.md`, `docs/lessons/inbox/2026-10-08-relay-gap-auto-merge.md` (Handoff), `docs/lessons/inbox/2026-10-08-worktree-cleanup-after-merge.md` (Skills), `docs/lessons/inbox/2026-10-08-red-main-hold.md` (Handoff)

## Outcome

When a branch has a posted Reviewer PASS and both serial STRICT runs end in exit 0 for the same tip, the STRICT runner merges it into local `main` by itself, cleans up, and writes one line that Handoff and Prime can watch. Nothing waits on a bot noticing a log.

## Why now

Twice in under a day a STRICT run went green and nothing merged for hours (430d75f green 11:36 PM PT, merged about 11:30 AM PT the next day; 5087c7f green 12:34 PM PT, merged 2:55 PM PT). A watcher that only wakes a bot is still a relay, and relays get missed. Merged worktrees also piled up because cleanup was a separate manual step.

## The two scripts

### `scripts/strict_run.sh <branch-or-main> [--merge] [--waiting "text"]`

1. Makes (or reuses) a detached checkout `/workspace/worktrees/strict-<shortsha>` at the branch tip, with `.venv` and `.env.postgres` symlinked to `/workspace/hello-db`.
2. Preflight first, in the STRICT checkout: `scripts/lessons_index.py` (must exit 0), then the hooks test `.cursor/hooks/test_guard.py` (what `make hooks-test` runs, called directly so it is not a make), each with the checkout's `.venv/bin/python` (override `STRICT_PY`) and a 120 second cap (`PREFLIGHT_TIMEOUT`). Output goes to `proof/<name>-strict-preflight.log` (same header and `exit N end` last line). If either fails, it prints the reason and the log's last lines on stderr, writes `not run: preflight failed (exit N)` into both STRICT logs (so no stale green log stays), and exits non-zero within seconds without starting either long run. A failing `main` preflight writes the red main hold, naming the preflight log.
   Then it runs `STRICT=1 make check` (ENV_FILE unset), then `ENV_FILE=.env.postgres STRICT=1 make check`, one after the other. The Postgres test lock (P0.14) may make the second run print "Waiting for the Postgres test lock"; that is normal.
3. Logs go to `/workspace/hello-db-status/proof/<name>-strict-sqlite.log` and `-pg.log`:
   - line 1: `branch <branch> tip <full sha> start <date -Iseconds>`
   - line 2: `cmd: <command>`
   - optional line 3: `waiting on this: <text>` (with `--merge` the default is `merge_reviewed.sh auto-merge on exit 0`)
   - last line: `exit N end <date -Iseconds>`
4. If the SQLite run fails, the Postgres run is not started. Its log still gets the header, a `not run:` line, and an `exit N end` line, so no stale green log is left for that branch.
5. With `--merge` (branches only), when both runs exit 0 it moves out of the STRICT checkout and calls `merge_reviewed.sh <branch>`.
6. Red main hold: when a `main` run ends non-zero (preflight, SQLite or Postgres), it appends one line to `/workspace/hello-db-status/HOLD_MERGES` (see the hold section). Branch runs never write the hold.

7. Results line: every run appends exactly one line to `proof/merge-results.log` (`RESULTS_LOG`, the same variable, file and `date -Iseconds` format as `merge_reviewed.sh`): `<iso> <branch> <full sha> STRICT-ONLY PASS`, or `<iso> <branch> <full sha> STRICT-ONLY FAILED <why>` where `<why>` is `preflight`, `sqlite rc=N`, `pg rc=N`, or `setup` (the STRICT checkout could not be made once the tip was known). With `--merge`, a green run writes no STRICT line because `merge_reviewed.sh` writes its own MERGED, REFUSED or FAILED line; a red run writes the FAILED line, so there is one line per run either way. Usage errors and an unknown branch exit 2 before a SHA exists and write nothing.

`<name>` is the branch name with every `/` replaced by `__` (`eval/x` becomes `eval__x`). For `main` it is `main-<shortsha>`. Exit code: the failing run's code, else the merge script's code with `--merge`, else 0.

### `scripts/merge_reviewed.sh [--dry-run] <branch>`

Runs every check, then merges only if all of them hold. If any fails it prints all the reasons, appends one REFUSED line, and exits 1 without touching `main`.

| Check | Guards against |
|---|---|
| Branch exists, is not `main`, is not `backup/*` or `eval/*` | Merging planted-defect or backup branches, or a typo. |
| Pass file `proof/reviews/<name>@<full tip sha>.pass` exists | Merging on an expected or private PASS. No file means no merge. |
| First line of the pass file is the full tip SHA | A commit landing after review. If only an older pass file exists the reason says "commit after review?". |
| Both STRICT logs exist, header names this branch and this tip, line 2 is a `STRICT=1` run (Postgres with `ENV_FILE=.env.postgres`), last line starts with `exit 0 end` | Stale logs from an older tip, non-STRICT runs that hide skipped gates, a run that crashed before its exit line, a red run. |
| `/workspace/hello-db-status/HOLD_MERGES` does not exist (checked again just before merging) | Moving `main` while Prime syncs Origin, or stacking branches on a main whose own STRICT went red. |
| `/workspace/hello-db` is on `main`, has no tracked changes, no merge in progress, and the tip is not already on main | Merging onto someone's half-finished edit or a wrong branch. |
| `git merge-tree --write-tree main <tip>` is clean | Leaving conflict markers in the shared main checkout. |

The merge is `git merge --no-ff -m "Merge <branch> (reviewed: pass @ <shortsha>; auto-merged by merge_reviewed.sh)" <full tip sha>`. It merges the reviewed SHA, not the branch name, so a commit that lands during the checks cannot ride along. If `git merge` still fails it runs `git merge --abort` and logs FAILED. A lock file (`/workspace/hello-db-status/.merge_reviewed.lock`) makes merges run one at a time. It never pushes, never deploys, never touches Origin, and never uses `--force` or `-D`.

**Not required: main unchanged since the STRICT logs started.** Handoff's lesson lists this check, but the team chose not to require it. Branches are tested on their own tip, and main gets its own serial STRICT after each merge (`scripts/strict_run.sh main`). Requiring an unmoved main would refuse every branch that was tested while another one merged, which brings back the waiting this tool exists to remove. The merge-tree check still stops textual conflicts.

`--dry-run` runs every check and prints what it would do, including the cleanup plan. It never writes to `merge-results.log`, so Handoff's watcher never sees dry runs.

## Results log

Every real run appends one plain line to `/workspace/hello-db-status/proof/merge-results.log`:

```
<ISO time> <branch> <full sha or -> MERGED main <new main sha>; cleanup: <steps>
<ISO time> <branch> <full sha or -> REFUSED <reason>; <reason>
<ISO time> <branch> <full sha> FAILED git merge failed and was aborted: <git output>
```

Handoff watches this file and posts the eight-field. Prime syncs Origin from MERGED lines.

## How Reviewer writes the pass file

Only a PASS writes a file. A FAIL writes nothing. Write it at the moment the PASS is posted in the room, never before:

```
b=<branch>; sha=$(git -C /workspace/hello-db rev-parse "$b")
mkdir -p /workspace/hello-db-status/proof/reviews
printf '%s\nPASS posted in Platform Base room %s\n' "$sha" "$(date '+%-I:%M %p PT')" \
  > "/workspace/hello-db-status/proof/reviews/${b//\//__}@$sha.pass"
```

The path is absolute. The first line is the full 40 character SHA and nothing else. Other lines are free text. Reviewer never merges and never runs `merge_reviewed.sh`. If the PASS lands after STRICT already went green, Coder (or Handoff) runs `scripts/merge_reviewed.sh <branch>` once the PASS is posted in the room.

The script does not check risk tiers, so the pass file is the only gate. On a T3 tip (deploy, secrets, money, outside sends), Reviewer writes the pass file only after Danny's go-ahead for that tip is posted in the room.

## The merge hold: who sets it and who clears it

`/workspace/hello-db-status/HOLD_MERGES` stops every merge while it exists. Its contents are the reason and show up in REFUSED lines. Two things set it:

| Set by | When | Line written | Cleared by |
|---|---|---|---|
| Prime | Before an Origin sync | `Origin sync of <sha> by Prime, <date -Iseconds>` | Prime, after the sync |
| `scripts/strict_run.sh main` | A main run ends non-zero (SQLite or Postgres) | `red main <full sha>: <failing log path>, <date -Iseconds>; clear by hand after fix` | A person (Coder), by hand, once a fix has merged and main's STRICT is green again |

**Prime's sync hold.** Before an Origin sync: `echo "Origin sync of <sha> by Prime, $(date -Iseconds)" > /workspace/hello-db-status/HOLD_MERGES`. After the sync, Prime removes the file only if it holds nothing but the sync line. If a `red main` line is in it, Prime deletes just the sync line and leaves the file in place.

**Red main hold.** The script never overwrites an existing hold. It appends its line, so a sync reason and a red main reason can sit side by side. The failing log path in the line is where to start. A red main is not cleared by a sync step and not by a later green branch run. To clear it, Coder lands the fix, reruns `scripts/strict_run.sh main` until both logs end in `exit 0 end`, then removes the `red main` line (or the file, if nothing else is in it) and posts that in the room.

After any hold is cleared, rerun `scripts/merge_reviewed.sh <branch>` for every branch refused with a HOLD reason while it was set. After a sync hold the STRICT logs stay valid, so no rerun of STRICT is needed. After a red main hold, the branch logs are also still valid for the tip check, but rerunning a branch whose files overlap the fix is the safer call.

## Cleanup after a merge

Following Skills' lesson, cleanup is part of the merge:

1. The branch worktree is removed with `git worktree remove` (no `--force`) only if `git status` shows nothing but the `.venv` and `.env.postgres` symlinks and no process has its cwd inside it (`readlink /proc/*/cwd`). The symlinks are unlinked first (their targets are never touched) and put back if the remove fails.
2. `git branch -d <branch>` (never `-D`), only once no worktree holds the branch.
3. The STRICT checkout `/workspace/worktrees/strict-<shortsha>` goes through the same guards.

A skipped step is not an error. Each step's result ("removed", "kept (not clean: ...)", "kept (pid N has it as cwd)", "branch deleted", "branch kept (...)") goes on the same MERGED line.

## Tests

`tests/test_merge_reviewed_script.py` builds a throwaway repo in `tmp_path` and points the scripts at it with `HELLO_DB_REPO`, `STATUS_DIR`, `PROOF_DIR` and `WORKTREES_DIR` (defaults are the real absolute paths). It covers a full merge with cleanup, each refusal (no pass file, commit after review, pass SHA not the tip, log not ending in exit 0, log for another tip or missing, HOLD set, dirty main, conflicting merge, backup branch), dry run, cleanup skipping a dirty and a busy worktree, and `strict_run.sh` end to end with a fake Makefile (green with `--merge`, and a failing SQLite run that never merges). The fake repo carries stand-in preflight scripts run with `STRICT_PY`: a failing lessons index or hooks test stops in seconds before either long run (a slow Makefile proves neither started), both STRICT logs say `not run`, and `merge_reviewed.sh` still refuses; lessons runs before hooks; a missing gate file fails closed. The results line is checked for a green STRICT-only run (PASS), each failure kind (`preflight`, `sqlite rc=2`, `pg rc=2`, `setup`), main runs (including a preflight failure writing the hold), and `--merge` runs (only merge_reviewed's line when green, also when it refuses; only the STRICT line when red). The red main hold is covered too: a red main SQLite run and a red main Postgres run each write the hold with the full SHA and the failing log path (and `merge_reviewed.sh` then refuses), an existing hold gets the line appended rather than overwritten, a green main writes nothing, and a red branch run writes nothing.

## Known Lows

1. A branch is tested alone, not as merged into the current main. Semantic conflicts with another branch merged meanwhile show up only in main's post-merge STRICT, which nothing starts automatically yet. When that main run goes red it now writes the red main hold, so no further branch stacks on the broken main (closed for "nothing reacts to a red main"; still open: starting the main run automatically).
2. The pass file is trust based. Anyone on the box can write one; it is a record of the posted verdict, not a signature.
3. A merge refused for HOLD_MERGES, or because the PASS came late, is not retried by itself. Someone has to rerun `merge_reviewed.sh` (see the hold section). A small watcher on `merge-results.log` could close this.
4. Untracked files in `/workspace/hello-db` are not checked. `git merge` refuses on its own if one would be overwritten, and that is logged as FAILED.
5. Two `strict_run.sh` runs on the same SHA share one STRICT checkout and the same log names; there is no lock for that case.
6. STRICT logs are per branch name, so a rerun on a new tip overwrites the old logs. That is fine for merging (the tip check), but the old logs are gone.
7. STRICT checkouts for `main` runs are not removed by these scripts.
8. A brand new branch with no commits yet points at a commit already on main, so a "merged branches" prune treats it as merged. That happened to this branch once on Oct 8; commit early or exclude live worktrees from prunes.
