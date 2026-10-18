# Deploy to Render (C6, staging)

Risk tier: **T3**. Nothing in this repo deploys by itself. Danny creates the Render Blueprint by hand after he approves this checklist. Agents never create Render accounts or services, never push, and never paste secrets.

Files:

| File | What it does |
|---|---|
| `render.yaml` | Render Blueprint: one web service, one background worker, one Render Postgres with PostGIS, one shared env group. All of it is the **staging** stack, built from `main` |
| `deploy/predeploy.sh` | The web service `preDeployCommand`: database check and PostGIS, `flask db upgrade`, then the offline seed when `SEED_ON_DEPLOY=1` |
| `deploy/predeploy_db.py` | Refuses a non Postgres `DATABASE_URL` when `REQUIRE_DB_ENGINE=postgresql`, then runs `CREATE EXTENSION IF NOT EXISTS postgis` |
| `tests/test_render_blueprint.py` | Offline check run by `make check`: the Blueprint parses, every command and env name exists in the repo, `SECRET_KEY` is generated once in the shared group, other secrets are `sync: false`, staging stays offline, and `predeploy.sh` (`set -eu`) runs twice cleanly on a throwaway SQLite file |

## What gets created

| Resource | Render name | Plan | Command |
|---|---|---|---|
| Web service (Docker) | `hello-db-staging-web` | `0.5c-512mb` (0.5 CPU, 512 MB) | `gunicorn -c gunicorn.conf.py wsgi:app`, health check `GET /health` |
| Background worker (Docker) | `hello-db-staging-worker` | `0.5c-512mb` | `flask --app wsgi worker` (job queue poller, data schedules tick, nightly digest) |
| Render Postgres 17 | `hello-db-staging-db` | `0.1c-256mb` (256 MB RAM), 5 GB disk | PostGIS enabled by the pre deploy step |
| Env group | `hello-db-staging-common` | none | Shared settings for both services, plus the Render generated `SECRET_KEY` |

Both services build the repo `Dockerfile` from branch `main`. Auto deploy is off (`autoDeployTrigger: "off"`), so a commit or an Origin sync never deploys by itself; each deploy is a manual Deploy click after Danny's go-ahead (T3). The region is `oregon` for all three, so they talk over Render's private network.

How a deploy runs:

1. Render builds the Docker image once per service.
2. On the web service only, Render runs `sh /app/deploy/predeploy.sh` on a separate instance: check the engine, ensure PostGIS, `flask db upgrade`, `flask seed` (staging). If any step fails, the deploy stops and the previous deploy keeps serving.
3. Render starts the new web instance and switches traffic once `GET /health` answers 200 (it checks the database with `SELECT 1`). `/health` is public, so on a database failure it answers 503 with a generic `database unavailable`; the driver detail (which can name the internal host or user) goes only to the service log.
4. The worker does not deploy by itself. Auto deploy is off, so deploying the web service leaves the worker on its previous commit. Deploy order is always: **web first, wait until that deploy shows Live** (so the pre deploy step has finished the migrations), **then Manual Deploy the worker** on the same commit. The worker never migrates, so it must not run new code ahead of the schema. Because migrations stay additive (expand, migrate, contract), the old worker on the new schema keeps working in the gap between the two deploys.

The image entrypoint (`deploy/entrypoint.sh`) migrates and seeds on start when `RUN_MIGRATIONS=1`. The Blueprint sets `RUN_MIGRATIONS=0` for both services, so on Render the entrypoint only runs the command and migrations happen exactly once per deploy, in the pre deploy step.

## Checklist for Danny

Before you start:

1. Approve this change (T3) and decide the open items in "Decisions" below.
2. Make sure the commit with `render.yaml` is on the hosted `main` branch Render will watch (today that is the Origin sync; the box repo is local only). See "Git source" below for which repo that is. Auto deploy is off, so a later push or sync to that `main` does not redeploy staging; each deploy is a manual **Manual Deploy** click after your go-ahead.
3. Nothing to generate: Render creates `SECRET_KEY` itself (`generateValue: true` in the env group), so nobody types, copies or stores it.

In Render:

4. Sign in to Render (Hobby workspace, $0 per month) and add a payment card. The paid plans above need it.
5. Account Settings, **Git Deployment Credentials**, **Add credential**, **Cursor Origin** (beta; you must be an admin of the Cursor workspace), and install the Render app for this codebase. Give it access to this one repo only. If that is not possible, use the GitHub mirror fallback in "Git source".
6. Optional: run `render blueprints validate render.yaml` with the Render CLI (v2.7.0 or later). The file already passes Render's published JSON schema (checked Oct 7, 2026).
7. Dashboard: **New > Blueprint**, pick the repo and branch `main`, Blueprint path `render.yaml`.
8. When Render asks for the `sync: false` values: `FRED_API_KEY`, `EIA_API_KEY`, `USDA_NASS_API_KEY`, `TIINGO_API_KEY`, `BLS_API_KEY` on the worker. Leave all blank. Staging never calls these APIs. Render does not ask for `SECRET_KEY`; it generates it in `hello-db-staging-common`.
9. Review the plan list Render shows (two `0.5c-512mb` services, one `0.1c-256mb` database with 5 GB) and click **Apply**. This is the step that starts billing.
10. Wait for the database to show Available, then the first web deploy. The pre deploy log should end with `PostGIS ... ready`, the Alembic upgrade to head, and `Skipping dev owner`.
    On Blueprint creation Render can start the first deploy of both services at the same time, so the worker may come up before the web pre deploy has migrated and log database errors for a minute. Once the web deploy shows **Live**, click **Manual Deploy** on the worker so it starts clean on the migrated schema.

After the first deploy:

11. Open `https://hello-db-staging-web.onrender.com/health` (or the URL Render shows). Expect HTTP 200, `"env": "staging"`, `"dialect": "postgresql"`.
12. Create your owner account from the web service **Shell** tab (paid services have one):
    `flask --app wsgi create-user YOUR_EMAIL --role owner`
    It prompts for the password. Staging never creates the default dev owner.
13. Sign in, click around (Commodities, Portfolio, World Data, alerts inbox). Data is the offline demo seed.
14. Check the worker log shows `Worker polling every 5s` and no errors after its manual deploy in step 10.
15. Recovery drill (report section 8 acceptance): on the database **Recovery** page click **Create export**, download it, and restore it into a scratch database with the `pg_restore` command Render shows. Note the date in the BOARD row.
16. Set a Render notification (email) for failed deploys, and an uptime monitor on `/health` if you want one outside Render.
17. Check the first invoice preview after a few days against "Cost" below.

Every later deploy (after your go-ahead), in this order:

1. Web service: **Manual Deploy**, **Deploy latest commit**. The pre deploy step migrates.
2. Wait until that web deploy shows **Live** and `/health` answers 200. If the pre deploy fails, stop here: the old web and old worker keep running on the old schema.
3. Worker: **Manual Deploy**, **Deploy a specific commit** if `main` moved meanwhile, so it runs the same commit SHA as the web deploy.

## Rollback plan

**Bad code, schema unchanged (most deploys).**
On the web service **Deploys** page click **Rollback** on the last good deploy and wait until it shows Live, then do the same on the worker, so both run the same commit. A Dashboard rollback turns auto deploy off for that service, so a new commit cannot undo it. Fix forward on `main`, then deploy again after your go-ahead in the usual order: web first, wait until it is Live (migrations done), then the worker. Auto deploy stays off unless you decide to turn it on. Hobby keeps the last 5 builds for rollback.

**Bad deploy with a migration.**
Render rollback reverts code, not the database. Our migrations are additive, so the old code runs on the newer schema; roll back the code as above (web, wait for Live, then worker) and leave the schema alone. Do not run `flask db downgrade` on staging or production as a reflex. The fix forward deploy migrates in the web pre deploy, so again deploy web first and the worker only after web is Live.

Migration downgrade policy:

1. Default is roll forward: write a new migration that fixes the problem.
2. A downgrade is allowed only for an additive migration whose new tables or columns hold nothing you need, only after a backup (below), and only from the web service Shell: `flask --app wsgi db downgrade <previous_revision>`. Then roll the code back.
3. A destructive or data rewriting migration (drop, rename, type change, backfill) is T3 on its own: it needs its own checklist, and a backup is taken right before the deploy that runs it.

**Backups before risky migrations.**
Render Postgres on a paid plan keeps point in time recovery for the last 3 days on Hobby (7 on Pro). Before any T2 or T3 migration reaches `main`:

1. Database **Recovery** page, **Create export** (a logical backup Render keeps for 7 days). Download it for anything you need longer.
2. Or from your machine: `pg_dump --dbname=<EXTERNAL_DATABASE_URL> -n public --no-owner > staging-YYYYMMDD.sql`.
3. To recover: **Restore Database** (point in time) creates a new database; check it, point `DATABASE_URL` at it (edit the env var on both services or the Blueprint `fromDatabase` name), redeploy, then retire the old one.

**Stop everything fast.**
Suspend the web service and the worker from their Settings pages. Suspended services stop billing compute; the database keeps its data (and its bill).

## Env vars and secrets

Set by `render.yaml` (no secrets):

| Name | Where | Value | Why |
|---|---|---|---|
| `APP_ENV` | group | `staging` | Selects `StagingConfig` (requires `SECRET_KEY`, secure cookies) |
| `DISPLAY_TZ` | group | `America/Los_Angeles` | Times on pages and the nightly hour |
| `LOG_JSON`, `LOG_LEVEL` | group | `true`, `INFO` | Structured logs in the Render log viewer |
| `SIGNUP_MODE` | group | `invite` | No open sign up |
| `RUN_MIGRATIONS` | group | `0` | The entrypoint does not migrate; the pre deploy step does |
| `CONNECTOR_ALLOW_NETWORK` | group | `false` | Staging makes no outbound connector, RSS or browser request. The app default is false too. |
| `WORLDDATA_BROWSER_LIVE_FETCH` | group | `0` | World Data browser feeds read fixtures only |
| `CONNECTOR_RAW_ARCHIVE` | group | `false` | Render disks are wiped on each deploy |
| `REQUIRE_DB_ENGINE` | group | `postgresql` | The pre deploy step refuses SQLite |
| `SECRET_KEY` | group | generated by Render (`generateValue: true`) | Session, CSRF and password reset signing. One value shared by web and worker; nobody holds it |
| `DATABASE_URL` | both | from `hello-db-staging-db` | Internal connection string; the app converts it to psycopg 3 |
| `PORT` | web | `5055` | Where Render routes traffic (gunicorn binds `0.0.0.0:5055` in the image) |
| `FORWARDED_ALLOW_IPS` | web | `*` | Trust Render's proxy headers so the app sees https |
| `PROXY_FOR_HOPS` | web | `1` (verify on staging) | Proxies that append to X-Forwarded-For; the client IP is taken that many places from the right |
| `SCHEDULER_ENABLED` | web | `false` | Jobs run only in the worker |
| `SEED_ON_DEPLOY` | web | `1` | Run the idempotent offline seed after each migration (staging demo data) |

Secrets (`sync: false`, typed once in the Dashboard, never in Git):

| Name | Where | Staging | Production later |
|---|---|---|---|
| `FRED_API_KEY`, `EIA_API_KEY`, `USDA_NASS_API_KEY`, `TIINGO_API_KEY` | worker | Leave blank | Danny's own free keys, when live refresh is approved |
| `BLS_API_KEY` | worker | Leave blank | Optional (BLS works without a key) |

Render ignores `sync: false` entries when it re syncs an existing Blueprint, so a new secret added later must also be typed in the Dashboard by hand.

`SECRET_KEY` (generated, not typed):

* It lives in the env group `hello-db-staging-common` with `generateValue: true`. Render makes a random base64 256 bit value when the Blueprint is created, and both services link the group, so web and worker always share it. Nobody generates, pastes or stores it. ([Blueprint spec: Generating random secrets and Environment groups](https://render.com/docs/blueprint-spec))
* Render generates the value only "if the environment variable doesn't already exist", so later Blueprint syncs keep the same key and nobody is signed out by a sync.
* Do not add a `SECRET_KEY` on either service, in `render.yaml` or the Dashboard: a value set on a service always overrides the linked group ([Environment groups](https://render.com/docs/configure-environment-variables)), and the two services would drift. `tests/test_render_blueprint.py` fails if the Blueprint sets one per service.
* `sync: false` is not allowed in a group (Render ignores it there), which is why the key is generated rather than prompted.
* To rotate it (this signs everyone out and voids open password reset links), edit the value in the env group in the Dashboard, then Manual Deploy web and then the worker. With auto deploy off, a group edit does not redeploy anything by itself.
* Production later gets its own group (for example `hello-db-prod-common`) with its own generated key, so staging and production never share one.

Deliberately **not** set: `DEV_OWNER_PASSWORD` (no default password owner on a public URL), `ALERT_WEBHOOK_URL` (outbound sends are T3), `ENABLED_APPS` (all apps on), `MAP_STYLE_URL` (Real Estate maps fall back to tables).

## Git source

Which repo Render builds from. Checked against Render's docs on Oct 7, 2026.

What Render supports:

* **Connected Git providers**: GitHub, GitLab, Bitbucket and **Cursor Origin (beta)**. After you connect a provider, Render can deploy any public or private repo that account can reach. ([Connect your Git provider](https://render.com/docs/git-provider), [Blueprint spec glossary](https://render.com/docs/blueprint-spec))
* **Public Git repository URL**: only for a public repo you don't belong to. It uses no credentials, so there are no auto deploys or PR previews. ([Web services](https://render.com/docs/web-services), [Deploys](https://render.com/docs/deploys))
* **Prebuilt image** from a registry (`runtime: image`). ([Deploy a prebuilt Docker image](https://render.com/docs/deploying-an-image))
* **Not supported**: an arbitrary private Git URL, or a deploy key or SSH key for a private repo. Render documents neither; a private repo has to come through one of the four connected providers (private submodules also use that provider's credentials).

Our repo is the private Origin repo `daniel-gabriner/platform-base` (Origin hosted, imported from the box, not a GitHub mirror).

Options:

**(c) Connect Cursor Origin directly (recommended).** Render supports Origin as a Git provider, so no mirror and no extra push are needed: checklist step 5 adds Origin under Account Settings, Git Deployment Credentials, and installs the Render app in the Cursor workspace. Limits from Render's docs:
* It is beta, and only an **admin of the Cursor workspace** can connect it. Danny owns the `daniel-gabriner` codebase, so this should be him; confirm in the Cursor dashboard.
* Origin is not a Render sign in method; sign in to Render with email, Google or GitHub, then add Origin as a deploy credential.
* For Origin repos that mirror a GitHub repo, Render turns off auto deploys and PR previews. That does not apply to ours (Origin hosted), and auto deploy is off anyway.
* Render's docs do not say Blueprints treat Origin differently from other providers, but nobody has tried it here. Step 7 (**New > Blueprint** picking the Origin repo) is the first real check; if Origin does not show up there, use (a).

**(a) Private GitHub mirror of Origin `main` (fallback).** Create a private repo under Danny's GitHub account (for example `dgabriner/platform-base`), install Render's GitHub app on that one repo, and point the Blueprint at it.
* Keeping it in sync: Origin's own GitHub sync goes the other way (GitHub is the source of truth and Origin mirrors it), so it cannot feed the mirror. Instead, the same step that does the Origin sync also pushes the same commit to the GitHub mirror's `main` (fast forward only, never force), then checks both show the same SHA.
* Who pushes: Prime, as part of the single Origin sync, and only with Danny's OK, because every push leaves the box. Coder and Reviewer never push.
* Cost: a private GitHub repo is free. The extra work is a second remote, a second push per sync, and the risk that the two drift if one push fails.

**(b) Prebuilt image from a registry.** Build the image outside Render, push it to a private registry Render can pull from (Docker Hub, GitHub Container Registry, GitLab Container Registry, Google Artifact Registry or AWS ECR), and switch both services to `runtime: image` with `image.url` and a registry credential.
* Extra work: something has to build and push the image on every release (a CI app on Origin such as Depot or Buildkite, or GitHub Actions on a mirror, which means (a) as well), plus a registry token (a personal access token with read rights; ECR passwords expire every 12 hours) stored in Render and rotated.
* Behavior: image services never auto deploy on a new tag; each deploy is **Manual Deploy** or a deploy hook. The image must be `linux/amd64`. Render pulls the image on every deploy, restart and scale up and keeps no copy, so rollback only works while the old image is still in the registry. The `preDeployCommand` still runs.
* Cost: the registry plan (free tiers limit private repos and storage) and CI minutes, on top of Render. It saves Render build minutes, but that is not worth the extra moving parts at this size.

**Recommendation: (c).** It is the only option with no new repo, no extra push and no new token, and it fits the current flow: the Origin sync is already the step that puts `main` on a hosted repo. Fall back to (a) if Danny is not a workspace admin or the beta integration fails at step 5 or 7. Skip (b) unless we later need images for another host too.

## What stays OFF in staging

* **Live World Data browser fetch**: `WORLDDATA_BROWSER_LIVE_FETCH=0`, and even if it were on, `CONNECTOR_ALLOW_NETWORK=false` makes `fetch_browser_body` read fixtures only.
* **World Data demo feeds**: the seed creates the three demo feeds (two RSS, one browser page) as **enabled**, but they read fixtures only while `CONNECTOR_ALLOW_NETWORK=false` (`fetch_feed_body` and `fetch_browser_body` return the fixture file and never open a connection). They are polled only when someone enqueues `poll_worlddata_feeds` or uses the feed Poll API; no schedule polls them. A feed added by hand with no fixture fails its poll instead of reaching the network.
* **Live data refresh**: the seed creates every Commodities catalog schedule **paused**, and `CONNECTOR_ALLOW_NETWORK=false` makes the shared HTTP transport refuse any connector request (FRED, EIA, NASS, Tiingo, BLS, Pink Sheet) and makes RSS feeds read fixtures. Connector keys are blank.
* **Outbound alerts**: no `ALERT_WEBHOOK_URL`; alerts stay in the in app inbox.
* **Open sign up**: `SIGNUP_MODE=invite`.
* **Jobs in the web process**: `SCHEDULER_ENABLED=false` on web; only the worker runs jobs.

Turning any of these on (for example live refresh with real keys) is its own T3 change with a checklist, and belongs to production, not staging.

## Cost

Prices from render.com/pricing, checked Oct 7, 2026 (Hobby workspace $0 per month plus compute):

| Item | Plan | Per month |
|---|---|---|
| Web service | `0.5c-512mb` | $7.00 |
| Background worker | `0.5c-512mb` | $7.00 |
| Postgres compute | `0.1c-256mb` | $6.00 |
| Postgres storage | 5 GB at $0.30 per GB | $1.50 |
| **Staging total** | | **about $21.50** |

Notes:

* Billing is prorated by the second; suspending the two services stops their compute charge.
* Why not Free: a free web service cannot run a `preDeployCommand` (no migrations), background workers have no free plan, and free Postgres expires after 30 days with no backups.
* Storage can grow later but never shrink, which is why the disk starts at 5 GB. Without `diskSizeGB` Render would default this tier to 15 GB ($4.50).
* Hobby includes 5 GB of bandwidth and 500 build pipeline minutes a month. Each commit to `main` builds two Docker images and runs one pre deploy, roughly 5 to 10 minutes, so about 50 to 100 merges a month fit; after that it is $5 per 1,000 minutes.
* A production stack later (same web and worker, `0.5c-1g` Postgres at $19 for 1 GB RAM, 5 GB disk) is about $34.50 more, about $56 for both. That is close to the report's $33 estimate for one stack (it left out storage).
* A custom domain is included (2 per Hobby workspace).

## Decisions for Danny

1. **Plans**: the staging plans above (about $21.50 a month), or a bigger database now.
2. **Region**: `oregon` (closest to Los Angeles). It cannot be changed after creation.
3. **Domain**: the free `onrender.com` URL only, or a custom name such as `staging.<your domain>` (DNS change on your side).
4. **Secrets**: `SECRET_KEY` is now generated by Render in the env group, so nobody holds it (no decision needed unless you want to hold it yourself). Confirm connector keys stay blank on staging.
5. **Git source and auto deploy**: recommended is to connect the private Origin repo directly (see "Git source"); the fallback is a private GitHub mirror, which adds a push per sync. Auto deploy ships `"off"`; turning it on to `commit` means every Origin sync redeploys staging (the web only, still without the worker ordering above), so that is your call.
6. **Production**: when to add a second stack (copy the three resources with `-prod` names, `APP_ENV=production`, `autoDeployTrigger: "off"` and manual deploys or a tag flow), and whether it gets live refresh.

## See also

A free single-process setup (SQLite, no worker) is `docs/self-host.md`. Backups you take yourself are `docs/backups.md`. This file and `render.yaml` stay the paid staging stack. Auto deploy stays off. Nothing in the free-host guide creates a Render service.
