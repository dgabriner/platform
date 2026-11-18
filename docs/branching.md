# Branches, commits, and handoffs

Local git only until Danny says otherwise. Nothing is pushed.

## Branches
- One task, one branch, named `<task id>-<short-slug>` (for example `p1.2-enabled-apps`).
- Work in a worktree: `git worktree add -b <branch> /workspace/worktrees/<branch> main`.
- Nobody edits the main checkout at `/workspace/hello-db` directly.
- Rebase on `main` before review if `main` moved. Never force anything onto `main`.

## Commits
- Imperative subject, 72 characters or less, saying what changed ("Add ENABLED_APPS registry").
- One logical change per commit. Migrations travel in the same commit as the model change.
- No secrets, `.env` files, databases, logs, or screenshots in commits. Only `*.example` env files.
- No en dashes or em dashes in commit messages or docs.

## Gate
- `make check` must pass on the branch: ruff, pytest on SQLite, pytest on Postgres when a profile exists, `flask db check` on a fresh database, gitleaks when installed. A SKIP line is reported, not hidden.

## Merge
1. Author runs `make check` and posts the branch and SHA in the team channel.
2. Platform Reviewer runs the checks independently and passes or fails.
3. Merges go only through `scripts/merge_reviewed.sh` (`--no-ff`), usually via `scripts/strict_run.sh <branch> --merge`, once Reviewer's pass file and both green STRICT logs are on disk (`docs/specs/auto-merge-reviewed.md`). Nobody merges their own unreviewed work.
   A hand `git merge --no-ff` happens only when Danny explicitly OKs it for that exact SHA; note his words on BOARD.md.
4. Handoff posts the eight-field handoff for the merged SHA.

## Eight-field handoff (local form)
1. Mission. 2. Branch and SHA. 3. Files changed. 4. Tests claimed vs evidenced (rerun, not quoted).
5. Sync: local only, or pushed (only with Danny's OK). 6. Running instance shows it (or "none").
7. `main` and anything shared untouched until merge. 8. Open risks.
