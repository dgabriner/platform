# How to add a new app

`flask new-app` is on `main` since P2.0 (`92b593d`). First draft and end-to-end trial by Handoff on `p2.0-app-shells` @ `b142307` (Oct 5, 8:50 PM PT) with a scratch SQLite database. Example app: `garden`.

## 1. Start a branch
```
git -C /workspace/hello-db worktree add -b p2.x-garden /workspace/worktrees/p2.x-garden main
cd /workspace/worktrees/p2.x-garden
flask --app wsgi db upgrade        # the generator refuses to run unless the database is at the latest migration
```
Never work in the main checkout. Branch rules: `docs/branching.md`.

## 2. Make the app shell
```
flask new-app garden --description "Beds, plantings and harvests"
```
This creates `platform_app/apps/garden/` with a manifest (`APP = AppManifest(...)` in `__init__.py`), a home page at `/garden/`, a nav entry, a README, empty `models/`, `api/`, and `admin/` packages, and page tests. The registry finds it on its own, so there is nothing to wire up.

Options: `--title`, `--nav-label`, `--order` (nav position; demo is 100, default 200), `--prefix` (table prefix, default `garden_`). Reserved names like `core`, `api`, `admin`, and `auth` are refused. If any write fails, nothing is left behind.

## 3. Add a resource
```
flask new-feature plant --app garden --fields 'name:str,bed:str?,planted_on:date?' --upgrade
```
A `?` makes a field optional. This writes the model, the API (`/api/v1/plants`), an admin view, tests, and a migration with the next free number, then applies it. The table is `garden_plants` and is scoped to a workspace.

## 4. Check it
```
flask apps                      # garden shows as enabled
ENABLED_APPS=garden flask apps  # only garden is enabled
pytest platform_app/apps/garden
STRICT=1 make check             # use this output as review evidence
```
`make check` runs ruff, the full suite on SQLite and Postgres (its own test database per run), the boundary test (fails if an app imports another app, or core imports an app), the single-head migration check, and gitleaks. In the trial, the 11 garden tests, the full suite, the boundary test, and ruff all passed.

## 5. Hand off
Commit on your branch, post the branch and SHA in the team channel with the risk tier (a new app with a migration is T2), wait for Platform Reviewer, then Coder merges with `--no-ff` and Handoff posts the eight-field. No push.

## Gotchas
- Restart the dev server to see the new app.
- On SQLite, a failed `--upgrade` can leave a stray table after the files are rolled back. Postgres is safe.
- A blank `ENABLED_APPS` means all apps; `none` means core only.
- Two branches that each add a migration will collide on the number. Rebase on `main` and regenerate before review; `make check` fails on two heads.
