# Spec: Hardening, settings, and a free self-host guide

- **Requested by:** Danny   **Owner (builder):** cloud agent
- **App:** core
- **Risk tier:** T3   **Date:** 2026-10-09

## Outcome (one sentence, observable)

A signed-in person can change their password, profile, timezone, and which apps show in the nav; cookie-authenticated writes require a CSRF token; staging and production set secure cookies; logs do not contain reset links or password fields; `make backup` and a written restore drill cover SQLite and Postgres; `/status` and the error pages are readable; `docs/self-host.md` compares free hosts and walks through PythonAnywhere.

## Why now

The app is about to be run for real, on a free host if possible, without opening a public sign-up or turning Render auto deploy on.

## Scope
- In: CSRF for cookie-authenticated requests including JSON, secure cookie flags, explicit scrypt password hashes, login and reset rate limits, admin view access audit, security headers, log redaction, settings page, additive user columns, backup and restore commands, friendly `/status` and error pages, self-host and backup docs, tests.
- Out (non-goals): deploying anything, editing `render.yaml` deploy behavior (auto deploy stays off), outbound email, a shared multi-worker rate limit store, turning connectors on, open sign-up.

## Allowed paths
- `platform_app/core/**`, `platform_app/apps/realestate/detail.py` (display timezone only), `platform_app/__init__.py`, `migrations/versions/0036_user_settings.py`, `tests/test_hardening.py`, `tests/test_settings.py`, `tests/test_backup.py`, `tests/test_migration_0036.py`, `Makefile`, `docs/self-host.md`, `docs/backups.md`, `docs/deploy.md` (see-also only), `README.md` (one account line and a docs pointer)

## Forbidden
- Cross-app imports, live API calls in tests, secrets in git, changing `render.yaml`, merging, pushing to `main`.

## Data and sources (if any)
| Source | Endpoint or file | Limits and budget | License note |
|---|---|---|---|
| none | local database only | n/a | n/a |

## Acceptance criteria (testable)
1. Given CSRF is on and a session cookie, when a JSON POST hits `/api/v1` without `X-CSRFToken` or a Bearer token, then the response is 400. A Bearer call and a cookieless token login still succeed.
2. Given staging or production and `SESSION_COOKIE_SECURE` unset, then session and remember cookies are secure, httponly, and SameSite Lax. Development stays insecure so local http works.
3. Given a new password, then the hash starts with `scrypt:32768:8:1$`. An older pbkdf2 hash still checks.
4. Given five failures, then login and the forgot-password form return 429. The reset token is not in the JSON log. Development may print it to the process output. Staging and production do not.
5. Given a workspace admin who is not the platform owner, when they open `/admin/`, then the response is 403. Every admin view overrides the default open `is_accessible`.
6. Given any HTML response, then nosniff, DENY, a Referrer-Policy, a Permissions-Policy, and a Content-Security-Policy are set. HSTS is set only for https in staging or production. Invite pages keep `no-referrer`.
7. Given a log extra named `password` or a URL with a userinfo password, then the JSON log shows `[redacted]`.
8. Given a signed-in user, when they save a name, a valid timezone, a new password, and an unchecked app, then the dashboard uses that name and timezone, the other session is signed out, and the app disappears from the nav and dashboard.
9. Given a SQLite file, when it is backed up, modified, and restored with confirmation, then the original row is back. Restore without confirmation raises. Postgres command lines use custom format, `--no-owner`, and `--clean` on restore.
10. Given `/status`, then the page says whether the database is reachable. `/health` stays JSON. A missing page and a 500 do not show a traceback.
11. `docs/self-host.md` compares the free options and has a PythonAnywhere walkthrough. DreamHost shared hosting is called out as not recommended because Passenger/WSGI is gone.

## Test plan
- Unit and request tests: `tests/test_hardening.py`, `tests/test_settings.py`, `tests/test_backup.py`, `tests/test_migration_0036.py`
- `make check` on SQLite and Postgres

## Rollout
- Feature flag: none. Settings are available to every signed-in user. Cookie secure flags follow `APP_ENV`.
- Migration plan (expand, migrate, contract): 0031 adds nullable `timezone` and `hidden_apps`, and `auth_rev` with server default 0. No backfill. Downgrade drops those columns. No table rebuild, so memberships stay attached. Contract is a later change if the columns are ever removed.

## Open questions (must be empty or answered before build)

Answered: per-app toggles are a personal nav and dashboard hide, not `ENABLED_APPS` and not an access-control change. Password reset stays without email; production does not log the link; `flask set-password` covers a lost password from a shell.

## Rollback

Revert the branch. If 0031 has been applied, `flask db downgrade 0030_re_watch_changes` drops the three columns. Existing passwords keep working (scrypt and older hashes both verify). No Render change to undo. No data delete beyond those new columns.
