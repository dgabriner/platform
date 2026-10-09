# Platform Base cloud lane launch template

Owner: Skills. Prime pastes this into every new Platform Base cloud agent prompt and fills the brackets.
Model: Auto or grok-4.7 only.

## Fill in
- Lane name: [short-kebab-name]
- Goal: [one paragraph, one task]
- Base SHA: [Origin main SHA the lane starts from]
- Reserved migration number: [from /workspace/hello-db-status/migrations-reserved.md (later docs/migrations-reserved.md), or "none"]
- Risk tier: [T1, T2 or T3]

## Rules for the lane (paste as is)
1. Read AGENTS.md first and follow it. One task, one branch.
2. Start from the base SHA above. If Origin main has moved when you finish, rebase onto it and name the new base in your report.
3. Migrations: use only the reserved number above. If you need one and none is reserved, stop and say so. Never pick your own number.
4. Numbers from any input (forms, CSV, JSON, outside APIs): parse with core `parse_finite()`, never a bare `float()`. WTForms Float and Decimal fields carry `Finite()`. Uploaded or fetched JSON uses `loads_finite()`. Add a test using `BAD_NUMBERS` (nan, inf, 1e400, -1).
5. Live network stays off. `CONNECTOR_ALLOW_NETWORK` defaults to False in every config and fallback. Tests use recorded HTTP only. Only Danny turns live fetch on.
6. Data labels: use core `data_badge(row)` (once it lands). Recorded real data shows "recorded" with source and date. Made-up values carry `example: true` and show "example data", and only `make demo` may seed them. Live data shows no badge. Seed registers definitions only.
7. No screenshots or large binaries in git. Proof images go to `/opt/cursor/artifacts/`. Docs images stay under 200 KB each, and nothing over 1 MB is committed.
8. No secrets. Env var names only, never values. Keys never in URLs or logs.
9. Workspace scope: every new route, page and import scopes to its workspace (`get_scoped_or_404` or `.scoped()`). Every write requires member or above. Every POST has `csrf_field()`. Each gets a test that another workspace's row returns 404.
10. Uploads (CSV, JSON): size and row caps, per-line errors, never a 500 on bad encoding or a huge cell, and formulas escaped on export.
11. Outside calls go through the core connector client (allowlist, budget, body cap). Never call a raw transport.
11a. Anything that sends to people (email, SMS, webhooks out) is off by default behind an env flag, has a test that nothing sends with the flag unset, and makes the lane T3 (Danny's go plus a rollback note). It also needs a sent-at marker so nothing goes twice, one validated recipient per send, absolute links built from a base URL, and tests that mock the send function (never open a real socket).
11b. Changes to login, sessions, cookies, CSRF, password hashing or security headers make the lane T3. List every UI fetch() or form the change could break, and test each one.
11c. Destructive commands (restore, drop, bulk delete, downgrade) need an explicit CONFIRM=yes and refuse staging or production without a separate flag. Files holding hashes, tokens or backups are written 600 in a 700 directory. No inline scripts, on*= handlers or javascript: links, so the CSP holds.
12. Run `make check` before finishing. It includes `check_finite` and `check_binary_size` once finite-parse lands. Say plainly if you skipped PG or gitleaks.
13. Plain English, no en or em dashes.

## Finish with
- Patches inside one file: `/opt/cursor/artifacts/lane.diff` (git format-patch output for base..HEAD, concatenated).
- Report: base SHA, head SHA, migration number used, files touched, tests run and skipped, any open risks.
