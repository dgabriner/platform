# C6b Deploy follow up (Render staging prep)

* **Requested by:** Platform Reviewer (C6 Lows 1 to 4) and Prime (generated key, Git source)   **Owner (builder):** Coder
* **App:** core (deploy config, `/health`)   **Risk tier:** T3 for the Blueprint and deploy docs (still prepare only, nothing deployed); T2 for the `/health` change in core   **Date:** 2026-10-07

## Goal
Close the C6 Lows and the two asks from Prime before Danny creates the Render Blueprint. Nothing deploys; no push, no Render account.

## Acceptance
1. Deploy order in `docs/deploy.md` (how a deploy runs, checklist step 10, later deploys, rollback): web first, wait until it is Live so the pre deploy migrations are done, then a manual deploy of the worker. Auto deploy is off, so the worker never follows by itself.
2. `deploy/predeploy.sh` uses `set -eu`; every optional variable it reads has an explicit default. Tested: runs twice cleanly, and runs with `SEED_ON_DEPLOY` unset (skips the seed).
3. "What stays OFF" says the World Data demo feeds seed as enabled but read fixtures only while `CONNECTOR_ALLOW_NETWORK=false` (checked in `rss.fetch_feed_body`, `browser.fetch_browser_body` and `_ensure_demo_feeds`).
4. `SECRET_KEY` is `generateValue: true` in `hello-db-staging-common`, which web and worker both link; neither service sets it. Other secrets stay `sync: false`. Test enforces all of it. Docs tables and decision 4 updated.
5. `docs/deploy.md` has a "Git source" section with Render doc links: Render supports Cursor Origin (beta) as a Git provider; arbitrary private Git URLs and deploy keys are not supported; options (a) GitHub mirror, (b) prebuilt image, (c) Origin direct; recommendation (c).
6. Public `/health` returns a generic `database unavailable` on a DB error; the driver detail goes to the `platform.health` log only. Test proves no host or user leaks.

## Out of scope
Creating Render resources, pushing, a GitHub mirror, a registry, production.
