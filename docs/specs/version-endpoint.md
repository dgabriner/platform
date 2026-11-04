# Spec: GET /version (version-endpoint)

- **Requested by:** Handoff   **Owner (builder):** Coder
- **App:** core
- **Risk tier:** T2   **Date:** 2026-10-24

## Outcome

`GET /version` returns JSON naming the deployed commit and the app environment, with no login, so a handoff can confirm which SHA is running.

## Scope

- In: public `GET /version`; SHA from `APP_GIT_SHA` or an explicit `VERSION_FILE`; one line in `docs/deploy-dreamhost.md`.
- Out: deploy script edits, a default `deploy-sha` read, calling git, auth or security-header changes, migrations.

## Allowed paths

- `docs/specs/version-endpoint.md`
- `docs/deploy-dreamhost.md` (one line only)
- `platform_app/core/version.py`
- `platform_app/core/observability.py` (register the blueprint only)
- `tests/test_version.py`

## Acceptance criteria

1. `APP_GIT_SHA` of exactly 40 hex characters wins. The body is `{"sha": "<those 40>", "short": "<first 7>", "app_env": "<ENV_NAME>"}`, `Cache-Control` is `no-store`, and no login is required.
2. Otherwise the first line of the file named by `VERSION_FILE` is used when that line is exactly 40 hex characters. `VERSION_FILE` unset reads nothing, including `deploy-sha` in the app root or its parent.
3. Any other value yields JSON `null` for `sha` and `short`. The response never echoes the raw env value, the raw file text, a path, or a hostname.
4. The view does not run git or a shell. A missing, unreadable, or non-file `VERSION_FILE` is null, not a 500.
5. `/settings`, `/dashboard`, and `/watchlists/` still require login.

No number is parsed, so there is no `BAD_NUMBERS` case. The route returns no workspace row.

## Rollout

No flag and no migration. The DreamHost doc tells `update.sh` to write `VERSION_FILE` after checkout. This lane does not change that script.

## Verification evidence

- `make check` on this branch: ruff, finite-check, binary-size, hooks-test 113/113, pytest on SQLite, `flask db upgrade` plus `flask db check` (no drift), gitleaks (no leaks). Result: `make check: passed, but SKIPPED: test-pg`.
- Postgres pytest was not run: this environment has no `.env.postgres`.
- Focused `pytest tests/test_version.py`: SHA from env, SHA from file, bad values are null, raw file text is not echoed, no login on `/version`, `/settings`, `/dashboard`, and `/watchlists/` still redirect to login.
