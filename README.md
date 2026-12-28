# Platform

A modular Flask and SQLAlchemy monolith. A shared core provides accounts, workspaces, an API,
an admin, a database-backed job queue and observability. Feature apps plug in by convention
(commodities, meals, projects, world data and others; see [Architecture](#architecture)).

It began as a starter template. The original "Hello, world!" greetings feature is kept as the
worked example resource, and `flask new-feature` scaffolds more resources the same way.

| Area | What you get |
|---|---|
| Data | SQLAlchemy 2 models, Alembic migrations (Flask-Migrate), `DATABASE_URL` for SQLite or Postgres |
| Config | `development` / `staging` / `production` / `testing` classes; secrets from env / `.env` |
| Accounts | Invite-only sign-up by default (`SIGNUP_MODE`), log in/out, password reset (signed token; development prints the link to the process output, staging and production do not), Settings for name, email, timezone, password, and nav apps, roles `owner` / `staff` / `driver`, `@roles_required` for pages + API, CSRF on cookie-authenticated requests |
| API | `/api/v1` CRUD with marshmallow validation, session **or** Bearer-token auth, OpenAPI 3 + Swagger UI at **`/docs`** (assets served locally) |
| Admin | Flask-Admin at **`/admin`** — owner-only, search, filters, CSV export, CSRF-protected forms |
| Jobs | DB-backed job queue + APScheduler (no Redis), retries/backoff, dedupe keys, nightly digest |
| Observability | JSON logs with request IDs, access log, **`/health`** (DB check), error hook → alert (log or webhook) |
| Deploy | Dockerfile (non-root, healthcheck), docker-compose (web + worker + optional Postgres), gunicorn. Paid staging: `docs/deploy.md`. Free single-machine setup: `docs/self-host.md`. Backups: `docs/backups.md` (`make backup`) |
| Quality | pytest suite (models, auth, API, admin, jobs, migrations, observability, generator) + Playwright smoke test, GitHub Actions CI |

---


## Click-around demo (`make demo`)

One command starts a seeded demo on port **5056** (or **5061+**) with its own database under
`/workspace/demo-data/`. It never opens `hello.db`, refuses ports below 5056, and refuses the
reserved shared-box ports 5055 and 5057 to 5060. `make demo-stop` only kills the demo pidfile
process (it never sweeps whatever is listening on the port). The seed fills all five apps via
the P2.5 fake series plus each app's `seed()` hook.

```bash
make demo          # prints URL + login email; password is in demo.password (mode 600)
make demo-stop     # stop only the demo pidfile process
# optional: scripts/demo_restart_check.sh  # start, start, stop smoke
```

Open the printed URL. Read the password from `/workspace/demo-data/demo.password` (not printed).
`DEMO_DB` must stay under `DEMO_DIR` (default `/workspace/demo-data`). Ready means `/health` returns 200.


## Architecture

One Flask app (a modular monolith): a shared **core** plus feature **apps** that plug in by
convention. The Python package is `platform_app` (not `platform`, which would shadow the stdlib).

```
hello-db/
├── wsgi.py                        # entrypoint: gunicorn wsgi:app / flask --app wsgi ...
├── conftest.py                    # shared pytest fixtures (app, client, users, login, token_for)
├── platform_app/
│   ├── __init__.py                # create_app(env, overrides): config → logging → db → models → auth → app pages → API → admin → jobs → CLI
│   ├── core/                      # shared platform code; never imports a specific app
│   │   ├── config.py              # Base/Development/Testing/Staging/Production config classes (APP_ENV)
│   │   ├── extensions.py          # db, migrate, login_manager, api (flask-smorest)
│   │   ├── registry.py            # discovers apps/<name>/, applies ENABLED_APPS, builds nav from manifests
│   │   ├── manifest.py            # AppManifest / NavItem (each app's APP = AppManifest(...))
│   │   ├── boundaries.py          # static check: apps never import each other, core never imports an app
│   │   ├── web.py                 # core landing page at / (only when no enabled app serves /)
│   │   ├── utils.py               # utcnow(), to_local()
│   │   ├── workspaces.py          # current workspace (X-Workspace / session / first), role ladder, scoped queries
│   │   ├── models/                # core models: user (API tokens), workspace + membership, counter, job, series (+ observations, schedules, ingest runs)
│   │   ├── auth/                  # decorators (roles_required), security (session/Bearer, CSRF, errors), routes (/signup /invite /login /logout /forgot /reset /dashboard /team)
│   │   ├── api/                   # API base (BEARER, Swagger assets, blueprint discovery) + auth.py (/api/v1/auth/*, /api/v1/users)
│   │   ├── admin/                 # OwnerModelView base, owner-only index, views/ (users, jobs)
│   │   ├── jobs/                  # queue.py (@job, enqueue, claim, retries), scheduler.py (APScheduler, nightly, data schedules), tasks.py (welcome_email, nightly_digest, always_fails)
│   │   ├── data/                  # time series: upsert, refresh service, schedules, refresh_series job, `flask data` CLI
│   │   ├── connectors/            # Connector base, registry, HTTP client (rate limit, retries), FakeTransport, fred.py
│   │   ├── observability.py       # JsonFormatter, request IDs/access log, error hook, alert()
│   │   ├── health.py              # /health (DB, jobs, scheduler) and /health/live
│   │   ├── generator.py           # `flask new-feature NAME --app APP` (prefixes, refs, choices)
│   │   ├── app_generator.py       # `flask new-app SLUG` (manifest, nav, home page, README, tests)
│   │   ├── testing.py             # make_row(): rows with placeholder values for tests
│   │   ├── cli.py                 # seed, create-user, jobs ..., worker, apps
│   │   ├── templates/             # base, _nav, error, auth/*, admin overrides
│   │   └── static/css/            # app.css (warm palette) + admin.css, no CDNs
│   └── apps/
│       ├── demo/                  # the reference app: greetings + generated products
│       │   ├── __init__.py        # APP manifest, seed(), dashboard_panel(user)
│       │   ├── models/            # greeting.py, product.py (all modules auto-imported)
│       │   ├── api/               # greetings.py (/api/v1/greetings), products.py (/api/v1/products)
│       │   ├── admin/             # greetings.py, products.py (register(admin))
│       │   ├── views.py           # pages: home (greeting, form, recent, visit counter), POST /greetings, legacy /api/greetings
│       │   ├── jobs.py            # greeting_posted job + nightly digest contributor
│       │   ├── templates/demo/    # home.html, _dashboard_panel.html
│       │   └── tests/             # test_products.py (generated)
│       ├── commodities/           # Commodities Tracker shell (cmd_commodities)
│       ├── portfolio/             # Macro Portfolio Planner shell (pf_holdings, pf_scenarios)
│       ├── realestate/            # Real Estate Watch shell (re_properties)
│       ├── meals/                 # Meal Planner shell (meal_recipes, meal_plan_entries)
│       └── projects/              # Project Builder shell (pb_projects, pb_tasks)
├── migrations/versions/           # ONE Alembic history for core + all apps: 0001 baseline ... 0018 data core
├── tests/                         # core + demo tests (+ Playwright e2e)
├── Dockerfile, docker-compose.yml, gunicorn.conf.py, deploy/entrypoint.sh
└── .github/workflows/ci.yml
```

Request flow: gunicorn → `create_app()` → before_request (request ID, CSRF, lazy scheduler
start) → Flask-Login loads the user from the session cookie **or** `Authorization: Bearer` →
view (guarded by `@roles_required`) → after_request writes one JSON access-log line.

### How apps plug in (`platform_app/core/registry.py`)

Every package in `platform_app/apps/` is an app. Nothing is registered by hand; core looks for:

| In `apps/<name>/` | Core does |
|---|---|
| `models/*.py` (or `models.py`) | imports them so SQLAlchemy/Alembic see the tables |
| `api/*.py` defining `blp` | registers the flask-smorest blueprint (OpenAPI at `/docs`) |
| `admin/*.py` defining `register(admin)` | adds the views to `/admin` |
| `views.py` defining `bp` | registers the page blueprint |
| `jobs.py` | imports it, so its `@job` tasks and `@nightly_contributor` hooks register |
| `connectors.py` (or `connectors/`) | imports it, so its `@register` data connectors appear (see docs/data.md) |
| `templates/` | adds it to the Jinja search path (namespace files as `templates/<name>/…`) |
| `__init__.py`: `APP = AppManifest(...)` | title, description, nav entries, home endpoint, nav order |
| `__init__.py`: `seed()` / `dashboard_panel(user)` | called by `flask seed` / rendered on `/dashboard` |
| `tests/` | collected by pytest (`testpaths = tests platform_app/apps`) |

Only **enabled** apps take part (see `ENABLED_APPS` below), except for models: models of every
discovered app are always imported, so the schema and the single Alembic history never depend on
which apps are enabled. The demo tables keep their names (`greetings`, `products`); every other
app prefixes its tables with the manifest's `table_prefix` (`cmd_`, `pf_`, `re_`, `meal_`, `pb_`, `opp_`).

#### The apps

The five side-project apps are starter shells (Phase 2): each has a manifest, a signed-in home
page on the shared layout with a nav entry, workspace-scoped models with one migration each, a
REST API with `<plural>:read` / `<plural>:write` scopes, admin views grouped under the app title,
an idempotent `seed()` with obviously fake rows, its own tests, and a README with next steps.
They import only core and work alone (`ENABLED_APPS=meals`) or together.

| App (`ENABLED_APPS` name) | Page | Tables | API (scopes) |
|---|---|---|---|
| Demo (`demo`) | `/` | `greetings`, `products` | `/api/v1/greetings`, `/api/v1/products` |
| Commodities Tracker (`commodities`) | `/commodities/` | `cmd_commodities` | `/api/v1/commodities` (`commodities:*`) |
| Macro Portfolio Planner (`portfolio`) | `/portfolio/` | `pf_holdings`, `pf_scenarios` | `/api/v1/holdings` (`holdings:*`), `/api/v1/scenarios` (`scenarios:*`) |
| Real Estate Watch (`realestate`) | `/realestate/` | `re_properties` | `/api/v1/properties` (`properties:*`) |
| Opportunities (`opportunities`) | `/opportunities/` | `opp_opportunities` and related `opp_*` tables | `/api/v1/opportunities` (`opportunities:*`) |
| Meal Planner (`meals`) | `/meals/` | `meal_recipes`, `meal_plan_entries` | `/api/v1/recipes` (`recipes:*`), `/api/v1/plan-entries` (`plan_entries:*`) |
| Project Builder (`projects`) | `/projects/` | `pb_projects`, `pb_tasks` | `/api/v1/projects` (`projects:*`), `/api/v1/tasks` (`tasks:*`) |

`tests/test_enabled_apps.py::test_each_app_works_alone` builds the app once per discovered app
with only that app enabled and checks its home page, nav, landing card and API, and that no other
app's routes answer.

#### Manifests and navigation

Each app declares itself in `apps/<name>/__init__.py`:

```python
from platform_app.core.manifest import AppManifest, NavItem

APP = AppManifest(
    name="demo",                        # must equal the package name (checked at startup)
    title="Demo",
    description="Greetings + products reference app",
    nav=[NavItem("Greetings", "demo.home")],   # NavItem(label, endpoint, roles=(), login_required=False)
    home_endpoint="demo.home",
    order=100,                          # lower comes first in the nav
)
```

The nav bar lists the `NavItem`s of enabled apps in manifest order. A `NavItem` can be public
(default), `login_required=True`, or limited to `roles=(...)`; entries whose endpoint does not exist
are skipped. An app without `APP` gets a default manifest (title from the name, no nav).

The brand/home link goes to `HOME_ENDPOINT` if set, else the first enabled app's `home_endpoint`,
else `/`. When no enabled app serves `/`, core registers a small landing page there that lists the
enabled apps and their nav entries.

#### Enabling apps: `ENABLED_APPS`

| `ENABLED_APPS` | Result |
|---|---|
| unset, empty, `all` or `*` | every discovered app |
| `none` | core only (auth, dashboard, admin, jobs, API auth) |
| `demo,inventory` | just those apps; an unknown name stops startup with an error |

A disabled app contributes no pages, API routes (or OpenAPI paths), admin views, nav entries,
templates, `seed()`, dashboard panel, jobs or nightly digest stats. Its tables stay (models are
always loaded) and the admin overview hides them. `@job` tasks are registered process-wide, so the
queue filters them: `enqueue()` of a disabled app's task raises `KeyError`, and rows already queued
for it stay `queued` until the app is enabled again (they are not failed). `flask apps` lists every
discovered app and whether it is enabled.

#### Import boundaries

An app may import `platform_app.core.*` and itself, never another app; core never imports an app.
`platform_app/core/boundaries.py` checks this statically (AST) and `tests/test_boundaries.py` runs it
on the real tree, so `make check` fails on a violation. It catches `import platform_app.apps.x`,
`from platform_app.apps.x... import`, `from platform_app.apps import x`, relative imports that leave
the app (`from ..x import`), and `importlib.import_module("platform_app.apps.x...")` with a literal
string. It cannot see dynamic module names or attribute access such as
`from platform_app import apps; apps.x`. Share code by moving it into core.

### Workspaces & roles

Every user belongs to one or more **workspaces** through a membership with one role. Roles form
a ladder, `viewer < member < admin < owner`: a check for `member` also admits admins and owners.

* **Current workspace.** API: the `X-Workspace` header (workspace id or slug), else the user's
  first workspace (oldest membership). Pages: the workspace picked in the nav switcher (stored in
  the session), else the first one. Naming a workspace you do not belong to answers 403 (a JSON
  body on the API, the 403 page on pages). Templates use the `safe_current_*` lookups in
  `core/workspaces.py`, which return None once the request's workspace was refused, so the 403
  page renders instead of raising again (P3.4). Views and role checks keep the raising lookups.
  Anonymous visitors see the `default` workspace, so the public home page keeps working.
* **Scoping.** Feature rows carry `workspace_id` (`WorkspaceScoped` mixin in
  `core/models/workspace.py`). Read through `Model.scoped()` and `Model.get_scoped_or_404(id)`:
  rows of other workspaces are invisible and answer 404, never 403, so their existence does not
  leak. New rows get the current workspace. During a request there is no fallback: creating a
  row when the request has no workspace (a signed-in user without memberships) fails with 403
  (`NoWorkspaceError`). Only the CLI, `flask seed` and jobs default to the `default` workspace.
* **Slugs** are lowercase letters, digits and dashes, and never only digits (an `X-Workspace`
  value that is all digits is always a workspace id). The model, CLI and admin all enforce it.
* **Checks.** `@requires_role("member")` (in `core/auth/decorators.py`): anonymous 401/redirect,
  no membership or too low a role 403. `@roles_required(...)` still works as a shim; the old names
  map `owner -> owner`, `staff -> member`, `driver -> viewer` and the lowest listed role is needed.
  `user.has_role(...)` follows the same rules for the current workspace.
* **Platform admin.** `/admin` spans all workspaces, so it is limited to owners of the `default`
  workspace. Owners of other workspaces manage their own team only.

| | anonymous | viewer | member | admin | owner |
|---|---|---|---|---|---|
| Home page, add greeting via form, `GET /api/v1/greetings` (default workspace for anonymous) | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /api/v1/greetings`, edit **own** greeting, dashboard, API token | | ✓ | ✓ | ✓ | ✓ |
| Edit any / delete greetings, `/team` page | | | ✓ | ✓ | ✓ |
| `GET /api/v1/users` (members of the current workspace) | | | | ✓ | ✓ |
| Generated resources (e.g. products): read / write / delete | | read | read, write | all | all |
| `/admin` (all workspaces) | | | | | owner of `default` |

New accounts come from invites (see below) or `flask create-user`. Owners change roles in `/admin` (Users has
"Role in the default workspace"; Memberships covers every workspace) or with
`flask workspaces add-member`. A workspace always keeps at least one owner, the `default`
workspace cannot be deleted, and a workspace that still owns rows cannot be deleted either.

**Migration `0007_workspaces` (stage 1 of 2).** Creates `workspaces` and `memberships`, adds the
`default` workspace, gives every existing user a membership there (`owner -> owner`,
`staff -> member`, `driver -> viewer`, anything else `viewer`), then adds `workspace_id` to
`greetings` and `products` as NULLable, backfills it with the default workspace and only then makes
it NOT NULL with an index and a foreign key. `users.role` is kept but no longer read, so a
downgrade to 0006 restores the old behaviour with the old roles. Stage 2 (a later revision) drops
`users.role`. `tests/test_migrations.py` upgrades a 0006 database with all three legacy roles and
checks the mapping, the backfill and the downgrade.

### Sign-up and invites (`SIGNUP_MODE`)

Sign-up is **invite-only by default** in every environment (`SIGNUP_MODE=invite`). Accounts are
created only with `flask create-user` or by accepting an owner's invite:

* In invite mode `GET` and `POST /signup` answer 404 and create nothing, and the nav and the login
  page hide the sign-up link. `SIGNUP_MODE=open` restores public sign-up (new accounts join the
  `default` workspace as `viewer`). Any other value stops the app at start-up.
* An **invite** is created by an owner of a workspace for one role there (`viewer`, `member` or `admin`; never `owner`),
  optionally for one email address, and expires (default 7 days, at most 30). Only a SHA-256 hash
  of its token is stored; the link `/invite/<token>` is shown once.
* Opening the link signed out creates the account (email fixed if the invite names one) with that
  membership and signs it in. Signed in, it adds the workspace to the current account (never
  lowers an existing role). An invite works **once**: used, revoked or expired links answer 410,
  unknown ones 404.
* Create them with `flask invites create` or in `/admin` -> Invites -> "New invite" (the page shows
  the link once, `Cache-Control: no-store`); list and revoke with `flask invites list|revoke` or
  the admin "Revoke" action. `/invite/*` responses set `Referrer-Policy: no-referrer`, and access
  logs redact the invite token in the path.

**Migration `0008_invites`** adds the `invites` table only.

### Service accounts & API tokens

Bots and integrations use a **service account**: a named, non-human principal that lives in one
workspace and has a **role ceiling** (`viewer`, `member` or `admin`; never `owner`). It cannot log
in; it only acts through **API tokens**.

* **Tokens.** A token belongs to a service account or to a user and is pinned to one workspace.
  The database keeps only its SHA-256 hash plus a display prefix (`hdbt_xxxxxxx`), the scopes,
  `expires_at`, `last_used_at` (updated at most once a minute) and `revoked_at`. The plaintext is
  shown exactly once, when the token is created, and is never logged.
* **Scopes** are `resource:action` strings such as `greetings:read`, `greetings:write`,
  `products:read` or `users:read`. Wildcards: `*:read` (read everything), `greetings:*`, `*:*`.
  `write` does not imply `read`. `flask tokens scopes` lists the scopes of the enabled apps.
* **Checks.** Views declare their scope with `@requires_scope("greetings:write")` next to
  `@requires_role("member")`. A token passes only if it has the scope **and** the role check passes
  for its service account's ceiling (or the user's membership role) in its workspace, so the
  effective access is the intersection of the two. A missing scope answers 403. Endpoints without a
  declared scope refuse tokens (default deny): pages, `/admin` and the dashboard are humans only;
  `/api/v1/auth/me` is open to tokens (`@token_allowed`) and reports the token's scopes.
* **Workspace pinning.** A token always works in its own workspace. `X-Workspace` naming another
  workspace answers 403. Rows of other workspaces stay invisible (404).
* **Failures.** An unknown, expired or revoked token, or one whose service account is disabled,
  answers 401 with `WWW-Authenticate: Bearer error="invalid_token"`. An invalid bearer is no
  longer treated as anonymous, even on public endpoints.
* **Generated features** declare `<plural>:read` (list, get) and `<plural>:write` (create, update,
  delete) automatically.
* **Expiry cap.** Every token expiry is at most 90 days (CLI, `POST /api/v1/auth/token`,
  admin, and service). `never` is refused for password and user tokens; CLI/admin may pass
  `never` only for service-account tokens.
* **Password tokens** (`POST /api/v1/auth/token`): exchange email + password for a scoped
  `hdbt_...` token pinned to one workspace (body field `workspace`, or the user's first
  membership) with an expiry (default `30d`; `never` is refused; at most 90 days). Optional
  `scopes` (default `*:*` for member+, `*:read` for viewer; write scopes requested by a viewer
  are capped to read). Failed password attempts are rate-limited in-process (5 failures per
  IP+email within 5 minutes, plus a per-IP cap across emails); this is not shared across
  workers. The same limiter applies to the web `/login` form.
* **Dashboard tokens.** The dashboard "Generate API token" button issues a scoped `hdbt_...`
  token pinned to the current workspace (default scopes by role, expiry 30d), not a legacy
  `hdb_` token.
* **Legacy personal tokens** (`hdb_...` issued before the dashboard switched to `hdbt_`) still
  work unscoped as the user, but each use logs a deprecation warning. **Removal date:
  2026-12-31.** Prefer the dashboard button, `POST /api/v1/auth/token`, or `flask tokens create`.
* **Revoked membership.** A user-owned scoped token whose owner is no longer a member of the
  token's workspace answers 401 (`membership revoked`) on every request, including
  `/api/v1/auth/me`.

```bash
flask service-accounts create inventory-bot --workspace default --role member
flask tokens create --service-account inventory-bot --scopes products:read,products:write --expires 90d
curl -s localhost:5055/api/v1/products -H "Authorization: Bearer hdbt_..."
flask tokens list
flask tokens revoke hdbt_abc1234   # id or prefix
```

Owners of the default workspace can do the same in `/admin`: Service accounts (create, disable)
and API tokens (list, revoke action, and an "Issue token" page that shows the plaintext once).

**Migration `0009_api_tokens`** adds `service_accounts` and `api_tokens`. It touches no existing
table; a downgrade drops both, so every scoped token stops working.

### Time series and data connectors

Core keeps shared time series (`series`, `observations`), refresh schedules
(`series_schedules`) and a log of every refresh (`ingest_runs`). Connectors fetch from outside
sources; the first is **FRED** (`FRED_API_KEY`). Without its key the app still starts and the
connector reports "not configured". Refreshes run through the job queue on a per-series
interval. Read API with scopes `series:read` / `series:write` (writes are platform-owner
only, since series are shared by every workspace), admin views under **Data**,
and `flask data ...` commands. Full guide: [docs/data.md](docs/data.md).

**Migration `0018_data_core`** adds the four tables only; a downgrade drops them.

---

## Setup (local)

```bash
cd /workspace/hello-db
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt       # app + pytest + playwright
cp .env.example .env                                 # then set SECRET_KEY etc.
export FLASK_APP=wsgi                                # or pass --app wsgi each time
.venv/bin/flask db upgrade                           # create / migrate the database
.venv/bin/flask seed                                 # default workspace, greeting, DEV owner (owner of default; not in production)
.venv/bin/flask run --port 5055                      # dev server, http://127.0.0.1:5055
```

Dev owner login (development only, from `.env` / `DEV_OWNER_*`):
**`owner@hello-db.local` / `BakeryOwner-dev-2026`** — change it, and never set
`DEV_OWNER_PASSWORD` in production (the seed command refuses there anyway).

### Running it the way this box does (gunicorn, background)

```bash
cd /workspace/hello-db
nohup .venv/bin/gunicorn -c gunicorn.conf.py wsgi:app >> server.log 2>&1 &
# binds 127.0.0.1:5055 (GUNICORN_BIND to change); SCHEDULER_ENABLED=true in .env runs jobs in-process
kill $(pgrep -f "gunicorn -c gunicorn.conf.py wsgi:app" | head -1)   # stop (master PID)
```

### Configuration (env vars)

| Variable | Default | Notes |
|---|---|---|
| `APP_ENV` | `development` | `development`, `staging`, `production`, `testing` |
| `SECRET_KEY` | dev fallback | **Required** in staging/production (app refuses to start); at least 32 characters not counting surrounding spaces, and never a placeholder such as `replace-me` |
| `DATABASE_URL` | `sqlite:///…/hello.db` | `postgresql://user:pass@host/db` also works (psycopg 3) |
| `DISPLAY_TZ` | `America/Los_Angeles` | timestamps stored UTC, shown in this zone |
| `LOG_LEVEL` / `LOG_JSON` | `INFO` / `true` | |
| `ALERT_WEBHOOK_URL` | unset | if set, alerts are POSTed as JSON (`{"text": …}` works for Slack/Discord-style hooks) |
| `SCHEDULER_ENABLED` | `false` (`true` in `.env.example`) | run the job poller + nightly task inside the web process |
| `JOB_POLL_SECONDS` / `NIGHTLY_HOUR` | `5` / `2` | nightly task runs at `NIGHTLY_HOUR:00` in `DISPLAY_TZ` (with cron, `flask jobs tick` enqueues it on the first tick at or after that hour) |
| `BACKUP_DIR` | unset (`backups/`) | default folder for `flask backup` |
| `PASSWORD_RESET_MAX_AGE` | `3600` | seconds |
| `SIGNUP_MODE` | `invite` | `invite`: accounts only via `flask create-user` or an owner's invite, `/signup` is 404; `open`: public sign-up |
| `DEV_OWNER_EMAIL` / `DEV_OWNER_PASSWORD` | see above | dev seeding only |
| `GUNICORN_BIND` / `GUNICORN_WORKERS` / `GUNICORN_THREADS` | `127.0.0.1:5055` / `2` / `4` | |
| `ENABLED_APPS` | unset (all apps) | comma list of apps under `platform_app/apps/`, `all`, or `none` (core only) |
| `HOME_ENDPOINT` | unset | Flask endpoint for the brand/home link; unset uses the first enabled app's manifest |
| `FRED_API_KEY` | unset | FRED connector key; unset = "not configured" (the app still starts) |
| `DATA_SCHEDULE_SECONDS` | `60` | how often the scheduler enqueues due series refreshes |
| `CONNECTOR_HTTP_TIMEOUT` / `CONNECTOR_MAX_RETRIES` | `30` / `3` | connector HTTP timeout (s) and retries on 429/5xx/network |
| `CONNECTOR_ALLOW_NETWORK` | `false` | `false` refuses connector, RSS and browser connections. Set `true` for live fetches. Tests force `false`. |

---

### Postgres profile (shared box)

Postgres 17 + PostGIS on localhost. Copy the example profile (never commit the real one):

```bash
cp .env.postgres.example .env.postgres   # then set USER/PASSWORD
# After a box restart, start the cluster (apt install does not auto-start here):
sudo pg_ctlcluster 17 main start
# one-time: user/db `hello` (role needs CREATEDB so pytest can make hello_test_<pid>_*_test),
# extension postgis, plus a seed `hello_test` (name must end in _test)
ENV_FILE=.env.postgres flask --app wsgi db upgrade
ENV_FILE=.env.postgres flask --app wsgi seed
ENV_FILE=.env.postgres pytest -q          # per-run DB hello_test_<pid>_<id>_test
pytest -q                                 # still the default: in-memory SQLite
make check                                # runs Postgres tests only when .env.postgres exists
```

`.env.postgres` (gitignored) sets `DATABASE_URL` (app) and `TEST_DATABASE_URL` (pytest).
TestingConfig refuses any Postgres URL whose database name does not end in `_test`.
Each pytest process creates `hello_test_<pid>_<id>_test` (the `hello` role needs `CREATEDB`)
and drops it on exit; leftover DBs whose pid is gone are pruned on the next run.

#### After a box reboot or reset

A reset can wipe the local installs that `make check` and `scripts/strict_run.sh` need: Postgres, PostGIS,
`make`, `gitleaks` and `.venv`. Check and repair them with:

```bash
scripts/box_restore.sh --dry-run   # read-only: prints OK or WOULD per step, exit 3 if anything would change
scripts/box_restore.sh             # installs and creates only what is missing (uses sudo), then PASS or FAIL
```

It reads the role, password, host, port and database names from `.env.postgres` (or `ENV_FILE`), installs
`postgresql-17`, `postgresql-17-postgis-3`, `postgresql-client-17`, `make` and `gitleaks` with apt, creates
or starts cluster `17/main`, creates the role with `CREATEDB`, both databases and PostGIS in each, checks a
login, and creates `.venv` or reinstalls `requirements-dev.txt` when a pin does not match. Running it twice
changes nothing the second time. Exit 0 pass, 1 a step failed, 2 bad usage, 3 dry run found changes.
It runs `sudo -n` (it fails rather than prompts), sends any SQL that holds the password to `psql` on stdin
(never argv), URL-decodes the password from the env file, and refuses to touch `.venv` while a `pytest` or
`make` process runs, since every worktree shares it.
If `.env.postgres` is missing and the role does not exist yet, it writes the file (mode 0600) with a random
password it never prints; if the role already exists it stops instead of changing the password (copy or
symlink the box's file). An existing file readable by group or others is warned about and set to 0600
(the dry run only reports it).

## Every command

```bash
# --- database / migrations (Flask-Migrate) ---
flask db upgrade                    # apply migrations
flask db migrate -m "message"       # autogenerate a migration after editing models
flask db downgrade [rev]            # roll back (e.g. `flask db downgrade base`)
flask db check                      # fail if models and migrations disagree
flask db history | current | heads

# --- accounts ---
flask seed                          # default workspace, greeting/visit counter, dev owner as its owner (dev owner skipped in production)
flask create-user EMAIL --role owner|admin|member|viewer [--workspace SLUG] [--name NAME]   # prompts for password
flask workspaces list
flask workspaces create SLUG --owner EMAIL [--name NAME]
flask workspaces add-member SLUG EMAIL --role owner|admin|member|viewer
flask invites create [--workspace SLUG] [--role viewer|member|admin] [--email EMAIL] [--expires 7d] [--created-by OWNER_EMAIL] [--base-url URL]   # prints the link once (never owner)
flask invites list [--all]          # prefixes only
flask invites revoke ID
flask service-accounts create NAME [--workspace SLUG] [--role viewer|member|admin] [--created-by EMAIL]
flask service-accounts list
flask service-accounts disable NAME [--workspace SLUG] [--enable]
flask tokens create --service-account NAME --scopes greetings:read,products:write [--expires 90d|12h|YYYY-MM-DD|never] [--name LABEL]   # never only for service accounts; max 90d otherwise
flask tokens create --user EMAIL [--workspace SLUG] --scopes ...    # personal scoped token
flask tokens list [--all]           # prefixes only, never the plaintext
flask tokens revoke ID|PREFIX
flask tokens scopes                 # declared scopes of the enabled apps

# --- background jobs ---
flask jobs tasks                    # list registered tasks
flask jobs enqueue NAME [--payload '{"user_id": 1}']
flask jobs run                      # run all due jobs once and exit
flask jobs list [--status failed] [--limit 20]
flask worker                        # foreground worker: queue poller + nightly scheduler

# --- data (see docs/data.md) ---
flask data connectors               # which connectors are configured (keys never shown)
flask data add-series fred DGS10 [--every 1d|6h|none] [--no-fetch] [--refresh]
flask data series [--source fred]
flask data refresh REF... [--full] [--enqueue] | --all | --due
flask data refresh-sources          # free catalog; keyed sources only when a key is set (network off by default)
flask data schedule REF --every 6h | --pause | --resume | --remove
flask data runs [--limit 20] [--series REF] [--status error]
flask data observations REF [--limit 10]
flask data prune-archive [--dry-run] # raw archive retention (max age / size cap; also nightly)

# --- apps ---
flask apps                          # discovered apps, enabled or disabled (ENABLED_APPS)

# --- generators ---
flask new-app SLUG [--title T] [--description D] [--prefix xx_] [--order 200] [--nav-label L]
flask new-feature NAME [--app demo] --fields "title:str,body:text?,price:float,qty:int,active:bool,due:date,at:datetime,parent:ref,status:a|b|c" [--prefix xx_] [--upgrade] [--no-migration] [--force]

# --- run ---
flask run --port 5055                               # dev server
gunicorn -c gunicorn.conf.py wsgi:app               # production server

# --- tests ---
make check                           # the merge gate: ruff, pytest, migrations check (see docs/branching.md)
make smoke                           # Playwright e2e only (skips if no browser). Screenshots: artifacts/smoke/
pytest                               # everything (e2e auto-skips if no browser)
pytest -m "not e2e"                  # fast unit/API suite
pytest platform_app/apps/demo        # one app's own tests (also: commodities, portfolio, realestate, meals, projects)
pytest -m e2e                        # same as make smoke (system Chrome or `playwright install chromium`)

# --- docker ---
SECRET_KEY=… docker compose up -d --build                                   # web + worker, SQLite volume
SECRET_KEY=… DATABASE_URL=postgresql://hello:hello@db:5432/hello docker compose --profile postgres up -d --build
docker compose logs -f web
```

(Inside the venv prefix commands with `.venv/bin/` or activate it; set `FLASK_APP=wsgi` or pass `--app wsgi`.)

---

## Features in detail

### 1. Migrations
* Core models live in `platform_app/core/models/`, app models in `platform_app/apps/<app>/models/`; naming conventions in `core/extensions.py` keep constraint names stable. There is a single Alembic history for everything.
* `0001_baseline` matches the original pre-Alembic `hello.db` and is idempotent, so the old
  database was upgraded **in place with its rows preserved** (backup in `backups/`).
  `0002` converts `created_at` TEXT → DATETIME without a lossy cast; `0003` users;
  `0004` jobs; `0005` products (generated); `0006` fixes the Postgres greetings id sequence;
  `0007` workspaces; `0008` invites; `0009` service accounts and API tokens; `0010` to `0017`
  the app shells (`cmd_commodities`, `pf_holdings`, `pf_scenarios`, `re_properties`,
  `meal_recipes`, `meal_plan_entries`, `pb_projects`, `pb_tasks`), each only creating its table; `0018` data core
  (series, observations, series schedules, ingest runs).
* `render_as_batch=True` so ALTERs work on SQLite; same migrations run on Postgres (CI matrix).

### 2. Config
`platform_app/core/config.py`: pick with `APP_ENV`. Staging/production require `SECRET_KEY`, set secure cookies,
and never seed default passwords. `.env` is loaded automatically (git-ignored); `.env.example` documents every key.

### 3. Accounts & roles
Passwords hashed with Werkzeug (scrypt). Reset tokens are signed with `SECRET_KEY`, expire after
an hour, and are bound to the current password hash (single use). The reset link is written to
the log/console (`[password-reset] …`) instead of being emailed. Login redirects only to local `next` URLs.
HTML forms carry a session CSRF token; Flask-Admin uses WTForms `SecureForm`.

### 4. REST API (`/api/v1`, docs at `/docs`, spec at `/openapi.json`)
```bash
TOKEN=$(curl -s -X POST localhost:5055/api/v1/auth/token -H 'Content-Type: application/json' \
  -d '{"email":"owner@hello-db.local","password":"BakeryOwner-dev-2026"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')
curl -s localhost:5055/api/v1/greetings?q=hello&limit=10
curl -s -X POST localhost:5055/api/v1/greetings -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"name":"Ann","message":"Hi"}'
curl -s -X PATCH localhost:5055/api/v1/greetings/1 -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"message":"Hello!"}'
curl -s -X DELETE localhost:5055/api/v1/greetings/1 -H "Authorization: Bearer $TOKEN"
curl -s localhost:5055/api/v1/auth/me -H "Authorization: Bearer $TOKEN"
```
Validation errors return `422` with per-field messages; auth errors are JSON `401`/`403`.
Tokens are stored as SHA-256 hashes; issuing a new one revokes the old. Users can also mint a
token from their dashboard. For bots use scoped service-account tokens (see "Service accounts &
API tokens"). The OpenAPI spec documents the `bearerAuth` scheme, the declared scopes and each
operation's `x-required-scopes`. The legacy `GET /api/greetings` endpoint is kept for compatibility.

### 6. Admin (`/admin`)
Owners of the default workspace only (others get 403; anonymous → login). Views: Workspaces, Memberships, Invites, Service accounts, API tokens, Data (Connectors, Series, Series schedules, Observations, Ingest runs), Users (active filter, role in the default workspace, set password,
hashes never shown or exported), Greetings, Jobs (re-queue action), plus generated resources.
Every list has search, filters, and **Export → CSV**.
The list page's bulk **Delete** action comes from core `OwnerModelView`: it turns the selected ids
into the key's type (Flask-Admin sends strings, which Postgres refuses against an integer key),
refuses the whole request with a flash if any id is not valid (`rowid=abc`), and deletes row by row
through `delete_model`, so a view's `on_model_delete` guard runs on every row. A view can set the
order with `bulk_delete_order(rows)` (portfolio transactions delete sells before buys).

### 8. Background jobs
`platform_app/core/jobs`: `enqueue(name, run_at=None, dedupe_key=None, **payload)` writes a row to `jobs`;
a poller (APScheduler, every `JOB_POLL_SECONDS`) claims rows atomically and runs the `@job`
function, retrying with exponential backoff (alert on final failure). Example jobs:
`welcome_email` (on sign-up or invite acceptance, log-only), `greeting_posted` (on every new greeting),
`nightly_digest` (core task, scheduled nightly at 02:00 PT; merges every app's
`@nightly_contributor` stats (demo adds the day's greeting counts), prunes finished jobs older than
30 days; deduped per date so multiple schedulers are safe). App tasks live in `apps/<app>/jobs.py`.
Run the scheduler in-process (`SCHEDULER_ENABLED=true`, starts on first request) or as a separate
`flask worker` process (what docker-compose does). Redis/RQ isn't needed.

### 9. Observability
* Logs: one JSON object per line (`ts`, `level`, `logger`, `msg`, `request_id`, plus extras); gunicorn uses the same formatter.
* Every response carries `X-Request-ID` (honours an incoming one); access log includes method, path, status, duration, user (or `service_account_id` and `token_id` for tokens).
* `GET /health` → `200 {"status":"ok","checks":{"database":{…},"jobs":{…},"data":{…},"scheduler":{…}}}` or `503` if the DB is down. `GET /health/live` is a trivial liveness probe.
* Unhandled exceptions → logged with traceback, `alert()` called, and a friendly 500 (JSON for `/api`). Alerts dedupe for 60 s. Add sinks with `observability.register_alert_handler(fn)`.

### 10. Generators

**New app.**
```bash
flask new-app commodities --title "Commodities Tracker" --description "..." --prefix cmd_ --order 110
```
writes `platform_app/apps/<slug>/`: `__init__.py` (manifest with a signed-in nav entry, home
endpoint, `table_prefix`, and an empty `seed()`), `views.py` (`GET /<slug>/` for viewers and up),
`templates/<slug>/home.html` (extends `base.html`), `README.md`, empty `models/ api/ admin/`
packages and `tests/test_pages.py` (sign-in redirect, shared layout and nav entry, and the app
alone with `ENABLED_APPS=<slug>` via the `app_with` fixture). It refuses existing or reserved
names and is all-or-nothing. Then add resources with `new-feature`:

```bash
flask new-feature product --app demo --fields "name:str,description:text?,price:float,in_stock:bool" --upgrade
```
writes into `platform_app/apps/<app>/` (`--app` defaults to `demo`; the app package must exist):
`models/product.py`, `api/products.py` (`/api/v1/products`), `admin/products.py`,
`tests/test_products.py`, plus `migrations/versions/0005_products_add_products.py` in the shared
history. Missing `models/ api/ admin/ tests/` packages in the target app are created. Unknown apps
and table names that already exist are rejected. The demo `product` resource is exactly this
command's output (`tests/test_generator.py` checks the committed files match).

Generated resources are workspace-scoped by default: the model uses `WorkspaceScoped`, the API
reads through `Model.scoped()` / `get_scoped_or_404()`, stamps `workspace_id` on create, and guards
read / write / delete with `requires_role("viewer" / "member" / "admin")`. The generated tests
include `test_workspace_isolation` (another workspace's rows are 404 and `X-Workspace` for a
foreign workspace is 403).

**Table prefixes and admin menus.** The table is `<table_prefix><plural>`. The prefix comes from
the app manifest (`AppManifest(table_prefix="cmd_")`, read statically) or `--prefix`; the demo app
has none, so its tables stay `greetings` and `products`. Admin views are grouped in a menu named
after the manifest title (demo: "Demo").

**Choices.** `--fields "status:new|watching|passed"` makes a short string column limited to those
values (422 otherwise, admin form shows a select). A required choice defaults to its first value;
`status:a|b?` is nullable.

**References.** `--fields "recipe:ref,day:date"` adds `recipe_id`, a foreign key to the `recipe`
resource of the same app (generate that one first), plus a `recipe` relationship. A required ref
cascades on delete (through the ORM, so SQLite behaves like Postgres); `recipe:ref?` is nullable and
is set to NULL instead. The API answers 422 when a body names a row of another workspace (or a
missing one), and lists accept `?recipe_id=` as a filter.

**Generated tests** cover the model, CRUD, roles, validation, scoped tokens (`<plural>:read` and
`<plural>:write` with real service-account tokens via the `scoped_token` fixture), workspace
isolation, OpenAPI `x-required-scopes`, the admin list and CSV export, and for refs the
cross-workspace 422, the list filter and the delete behavior. `platform_app/core/testing.py`
(`make_row`) builds referenced rows with placeholder values.

The command is all-or-nothing. Before it writes anything it checks that the database is at the
latest migration (otherwise autogenerate would produce a wrong revision) and stops with
"Run `flask db upgrade` first" if not; `--no-migration` skips that check. If a later step fails
(importing the model, `flask db migrate`, or `--upgrade`), every file it created is deleted again,
including new package `__init__.py` files and the Alembic revision, and files it replaced with
`--force` get their previous content back. A failed `--upgrade` leaves the database where Alembic
left it (the revision runs in a transaction on SQLite and Postgres).

---

## Tests & CI
`pytest` runs against in-memory SQLite (`TestingConfig`); `tests/test_migrations.py` runs the real
Alembic chain (fresh DB + legacy hello.db upgrade + downgrade). `tests/test_smoke_e2e.py` boots a live
server and drives the demo app with Playwright (home, add greeting, login, admin, docs).
`tests/test_apps_smoke_e2e.py` logs in as the seeded owner and opens each other app home plus one
key flow (commodities detail, portfolio holdings and returns, real estate watch areas and a
property, a World Data thesis with linked series, a project with tasks). Meals is left out on
purpose; add `("meals-home", "/meals/", "Meal Planner", "[data-app-home='meals']")` to
`SMOKE_HOMES` when that app is on main. `make smoke` runs both files. Screenshots land in
`artifacts/smoke/` (or `SMOKE_ARTIFACTS`).
`.github/workflows/ci.yml` runs migrations on SQLite **and** Postgres, the unit suite, then the browser test.

## Deploy notes
* `docker compose` publishes only `127.0.0.1:5055`; Postgres has no published port. Put a TLS reverse proxy (Caddy/nginx) in front for real users.
* The container entrypoint runs `flask db upgrade` (+ `seed`, which is a no-op in production) before gunicorn.
* Create the first production owner with `docker compose exec web flask --app wsgi create-user you@example.com --role owner`.

## Known limitations / stubs
* No email provider: password-reset and welcome emails are logged, not sent.
* CSRF is enforced for HTML forms; JSON API calls rely on Bearer tokens / SameSite=Lax cookies.
* Login and `/auth/token` share an in-process failed-attempt limiter (per IP+email and per IP across emails; not shared across workers). Add Flask-Limiter + Redis for production multi-process use.
* Docker files are written and lint-checked but not built on this box (no Docker available); Postgres path is exercised in CI, not locally.
