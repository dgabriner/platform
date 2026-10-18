# d1-dreamhost-shared: run Platform Base on DreamHost shared hosting

Risk tier: T3 when deployed (deploy, secrets). The branch itself adds a deploy-only dependency (`flup`, in `requirements-dreamhost.txt` only) and a small `core/config.py` change.

Goal: Platform Base runs for free on Danny's existing DreamHost Shared Unlimited plan at platform.sourflour.org, next to the bakery sites, without touching them.

Acceptance:
1. `deploy/dreamhost/dispatch.fcgi` serves the app through FastCGI (Passenger is not offered on shared plans since March 31, 2024).
2. Settings come from `~/platform-data/platform.env` (outside the web root) or `ENV_FILE`. `APP_ENV` defaults to production.
3. The app refuses to start when debug is on, cookies are not HTTPS only, `SIGNUP_MODE` is not invite, or `SECRET_KEY` is missing.
4. Staging and production set `REMEMBER_COOKIE_SECURE` along with `SESSION_COOKIE_SECURE`.
5. Links never contain `dispatch.fcgi`. `.htaccess` redirects HTTP to HTTPS and serves only `dispatch.fcgi`.
6. SQLite file outside the web root is the database (see docs/deploy-dreamhost.md for why).
7. `tests/test_dreamhost_entry.py` covers 1 to 5 offline. `make check` stays green.
