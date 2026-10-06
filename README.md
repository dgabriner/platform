# Hello, DB — Flask app starter template

A small, warm-looking Flask + SQLAlchemy app that doubles as a **reusable starter template**.
The original "Hello, world!" greetings feature is kept as the worked example resource, and
`flask new-feature` scaffolds more resources the same way.

| Area | What you get |
|---|---|
| Data | SQLAlchemy 2 models, Alembic migrations (Flask-Migrate), `DATABASE_URL` for SQLite or Postgres |
| Config | `development` / `staging` / `production` / `testing` classes; secrets from env / `.env` |
| Accounts | Sign up, log in/out, password reset (signed token; link is **logged**, not emailed), roles `owner` / `staff` / `driver`, `@roles_required` for pages + API, CSRF on forms |
| API | `/api/v1` CRUD with marshmallow validation, session **or** Bearer-token auth, OpenAPI 3 + Swagger UI at **`/docs`** (assets served locally) |
| Admin | Flask-Admin at **`/admin`** — owner-only, search, filters, CSV export, CSRF-protected forms |
| Jobs | DB-backed job queue + APScheduler (no Redis), retries/backoff, dedupe keys, nightly digest |
| Observability | JSON logs with request IDs, access log, **`/health`** (DB check), error hook → alert (log or webhook) |
| Deploy | Dockerfile (non-root, healthcheck), docker-compose (web + worker + optional Postgres), gunicorn |
| Quality | pytest suite (models, auth, API, admin, jobs, migrations, observability, generator) + Playwright smoke test, GitHub Actions CI |

---

## Architecture

```
hello-db/
├── wsgi.py                    # entrypoint: gunicorn wsgi:app / flask --app wsgi ...
├── app/
│   ├── __init__.py            # create_app(env, overrides): config → logging → db → auth → blueprints → API → admin → jobs → CLI
│   ├── config.py              # Base/Development/Testing/Staging/Production config classes (APP_ENV)
│   ├── extensions.py          # db, migrate, login_manager, api (flask-smorest)
│   ├── utils.py               # utcnow(), to_local()
│   ├── models/                # one module per model, ALL auto-imported (greeting, counter, user, job, product…)
│   ├── auth/
│   │   ├── decorators.py      # roles_required(...), login_required
│   │   ├── security.py        # session + Bearer-token loaders, CSRF, JSON/HTML error pages
│   │   └── routes.py          # /signup /login /logout /forgot /reset/<token> /dashboard /team
│   ├── web/routes.py          # home page (greeting, form, recent list, visit counter), legacy /api/greetings
│   ├── api/                   # every module with `blp` is auto-registered (auth.py, greetings.py, products.py…)
│   ├── admin/                 # OwnerModelView base + views/ (auto-discovered: users, greetings, jobs, products…)
│   ├── jobs/                  # queue (enqueue/run_pending/scheduler) + tasks.py (@job functions)
│   ├── observability.py       # JsonFormatter, request IDs/access log, /health, error hook, alert()
│   ├── generator.py           # `flask new-feature`
│   ├── cli.py                 # seed, create-user, jobs …, worker
│   ├── templates/             # Jinja templates (base, home, auth/*, admin overrides)
│   └── static/css/            # app.css (warm palette) + admin.css — no CDNs
├── migrations/versions/       # 0001 baseline … 0005 products
├── tests/                     # pytest (+ Playwright e2e)
├── Dockerfile, docker-compose.yml, gunicorn.conf.py, deploy/entrypoint.sh
└── .github/workflows/ci.yml
```

Request flow: gunicorn → `create_app()` → before_request (request ID, CSRF, lazy scheduler
start) → Flask-Login loads the user from the session cookie **or** `Authorization: Bearer` →
view (guarded by `@roles_required`) → after_request writes one JSON access-log line.

**Auto-discovery** is what makes the generator work without editing any registry:
`app/models/*.py` are imported on startup, `app/api/*.py` with a `blp` are registered, and
`app/admin/views/*.py` expose `register(admin)`.

### Roles & permissions

| | anonymous | driver | staff | owner |
|---|---|---|---|---|
| Home page, add greeting via form, `GET /api/v1/greetings` | ✓ | ✓ | ✓ | ✓ |
| `POST /api/v1/greetings`, edit **own** greeting, dashboard, API token | | ✓ | ✓ | ✓ |
| Edit any / delete greetings, `/team` page | | | ✓ | ✓ |
| `/admin`, `GET /api/v1/users` | | | | ✓ |
| Generated resources (e.g. products): read / write / delete | | read | read, write | all |

New sign-ups get `driver`; an owner promotes users in `/admin` → Users.

---

## Setup (local)

```bash
cd /workspace/hello-db
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt       # app + pytest + playwright
cp .env.example .env                                 # then set SECRET_KEY etc.
export FLASK_APP=wsgi                                # or pass --app wsgi each time
.venv/bin/flask db upgrade                           # create / migrate the database
.venv/bin/flask seed                                 # seed greeting + DEV owner account (not in production)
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
| `SECRET_KEY` | dev fallback | **Required** in staging/production (app refuses to start) |
| `DATABASE_URL` | `sqlite:///…/hello.db` | `postgresql://user:pass@host/db` also works (psycopg 3) |
| `DISPLAY_TZ` | `America/Los_Angeles` | timestamps stored UTC, shown in this zone |
| `LOG_LEVEL` / `LOG_JSON` | `INFO` / `true` | |
| `ALERT_WEBHOOK_URL` | unset | if set, alerts are POSTed as JSON (`{"text": …}` works for Slack/Discord-style hooks) |
| `SCHEDULER_ENABLED` | `false` (`true` in `.env.example`) | run the job poller + nightly task inside the web process |
| `JOB_POLL_SECONDS` / `NIGHTLY_HOUR` | `5` / `2` | nightly task runs at `NIGHTLY_HOUR:00` in `DISPLAY_TZ` |
| `PASSWORD_RESET_MAX_AGE` | `3600` | seconds |
| `DEV_OWNER_EMAIL` / `DEV_OWNER_PASSWORD` | see above | dev seeding only |
| `GUNICORN_BIND` / `GUNICORN_WORKERS` / `GUNICORN_THREADS` | `127.0.0.1:5055` / `2` / `4` | |

---

### Postgres profile (shared box)

Postgres 17 + PostGIS on localhost. Copy the example profile (never commit the real one):

```bash
cp .env.postgres.example .env.postgres   # then set USER/PASSWORD
# After a box restart, start the cluster (apt install does not auto-start here):
sudo pg_ctlcluster 17 main start
# one-time: user/db `hello`, extension postgis, plus `hello_test` (name must end in _test)
ENV_FILE=.env.postgres flask --app wsgi db upgrade
ENV_FILE=.env.postgres flask --app wsgi seed
ENV_FILE=.env.postgres pytest -q          # 64 tests against hello_test
pytest -q                                 # still the default: in-memory SQLite
make check                                # runs Postgres tests only when .env.postgres exists
```

`.env.postgres` (gitignored) sets `DATABASE_URL` (app) and `TEST_DATABASE_URL` (pytest).
TestingConfig refuses any Postgres URL whose database name does not end in `_test`.

## Every command

```bash
# --- database / migrations (Flask-Migrate) ---
flask db upgrade                    # apply migrations
flask db migrate -m "message"       # autogenerate a migration after editing models
flask db downgrade [rev]            # roll back (e.g. `flask db downgrade base`)
flask db check                      # fail if models and migrations disagree
flask db history | current | heads

# --- accounts ---
flask seed                          # seed greeting/visit counter + dev owner (skipped in production)
flask create-user EMAIL --role owner|staff|driver [--name NAME]   # prompts for password

# --- background jobs ---
flask jobs tasks                    # list registered tasks
flask jobs enqueue NAME [--payload '{"user_id": 1}']
flask jobs run                      # run all due jobs once and exit
flask jobs list [--status failed] [--limit 20]
flask worker                        # foreground worker: queue poller + nightly scheduler

# --- generator ---
flask new-feature NAME --fields "title:str,body:text?,price:float,qty:int,active:bool,due:date,at:datetime" [--upgrade] [--no-migration] [--force]

# --- run ---
flask run --port 5055                               # dev server
gunicorn -c gunicorn.conf.py wsgi:app               # production server

# --- tests ---
pytest                               # everything (e2e auto-skips if no browser)
pytest -m "not e2e"                  # fast unit/API suite
pytest -m e2e                        # Playwright smoke test (uses system Chrome or `playwright install chromium`)

# --- docker ---
SECRET_KEY=… docker compose up -d --build                                   # web + worker, SQLite volume
SECRET_KEY=… DATABASE_URL=postgresql://hello:hello@db:5432/hello docker compose --profile postgres up -d --build
docker compose logs -f web
```

(Inside the venv prefix commands with `.venv/bin/` or activate it; set `FLASK_APP=wsgi` or pass `--app wsgi`.)

---

## Features in detail

### 1. Migrations
* Models live in `app/models/`; naming conventions in `extensions.py` keep constraint names stable.
* `0001_baseline` matches the original pre-Alembic `hello.db` and is idempotent, so the old
  database was upgraded **in place with its rows preserved** (backup in `backups/`).
  `0002` converts `created_at` TEXT → DATETIME without a lossy cast; `0003` users;
  `0004` jobs; `0005` products (generated).
* `render_as_batch=True` so ALTERs work on SQLite; same migrations run on Postgres (CI matrix).

### 2. Config
`app/config.py` — pick with `APP_ENV`. Staging/production require `SECRET_KEY`, set secure cookies,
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
token from their dashboard. The legacy `GET /api/greetings` endpoint is kept for compatibility.

### 6. Admin (`/admin`)
Owner-only (others get 403; anonymous → login). Views: Users (role/active filters, set password,
hashes never shown or exported), Greetings, Jobs (re-queue action), plus generated resources.
Every list has search, filters, and **Export → CSV**.

### 8. Background jobs
`app/jobs`: `enqueue(name, run_at=None, dedupe_key=None, **payload)` writes a row to `jobs`;
a poller (APScheduler, every `JOB_POLL_SECONDS`) claims rows atomically and runs the `@job`
function, retrying with exponential backoff (alert on final failure). Example jobs:
`welcome_email` (on sign-up, log-only), `greeting_posted` (on every new greeting),
`nightly_digest` (scheduled nightly at 02:00 PT — counts the day's greetings, prunes finished
jobs older than 30 days; deduped per date so multiple schedulers are safe).
Run the scheduler in-process (`SCHEDULER_ENABLED=true`, starts on first request) or as a separate
`flask worker` process (what docker-compose does). Redis/RQ isn't needed.

### 9. Observability
* Logs: one JSON object per line (`ts`, `level`, `logger`, `msg`, `request_id`, plus extras); gunicorn uses the same formatter.
* Every response carries `X-Request-ID` (honours an incoming one); access log includes method, path, status, duration, user.
* `GET /health` → `200 {"status":"ok","checks":{"database":{…},"jobs":{…},"scheduler":{…}}}` or `503` if the DB is down. `GET /health/live` is a trivial liveness probe.
* Unhandled exceptions → logged with traceback, `alert()` called, and a friendly 500 (JSON for `/api`). Alerts dedupe for 60 s. Add sinks with `observability.register_alert_handler(fn)`.

### 10. Generator
```bash
flask new-feature product --fields "name:str,description:text?,price:float,in_stock:bool" --upgrade
```
creates `app/models/product.py`, `migrations/versions/0005_products_add_products.py`,
`app/api/products.py` (`/api/v1/products`), `app/admin/views/products.py`, `tests/test_products.py`.
That `product` resource was generated with exactly this command and is kept as a demo.

---

## Tests & CI
`pytest` runs against in-memory SQLite (`TestingConfig`); `tests/test_migrations.py` runs the real
Alembic chain (fresh DB + legacy hello.db upgrade + downgrade). `tests/test_smoke_e2e.py` boots a live
server and drives it with Playwright (home → add greeting → login → admin → docs).
`.github/workflows/ci.yml` runs migrations on SQLite **and** Postgres, the unit suite, then the browser test.

## Deploy notes
* `docker compose` publishes only `127.0.0.1:5055`; Postgres has no published port. Put a TLS reverse proxy (Caddy/nginx) in front for real users.
* The container entrypoint runs `flask db upgrade` (+ `seed`, which is a no-op in production) before gunicorn.
* Create the first production owner with `docker compose exec web flask --app wsgi create-user you@example.com --role owner`.

## Known limitations / stubs
* No email provider: password-reset and welcome emails are logged, not sent.
* CSRF is enforced for HTML forms; JSON API calls rely on Bearer tokens / SameSite=Lax cookies.
* No rate limiting on login (add Flask-Limiter + Redis for production).
* Docker files are written and lint-checked but not built on this box (no Docker available); Postgres path is exercised in CI, not locally.
