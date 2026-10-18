# d1-dreamhost-shared: run Platform Base on DreamHost shared hosting

Risk tier: T3 when deployed (deploy, secrets). The branch itself adds a deploy-only dependency (`flup`, in `requirements-dreamhost.txt` only) and a small `core/config.py` change.

Goal: Platform Base runs for free on Danny's existing DreamHost Shared Unlimited plan at platform.sourflour.org, next to the bakery sites, without touching them.

Acceptance:
1. `deploy/dreamhost/dispatch.fcgi` serves the app through FastCGI (Passenger is not offered on shared plans since March 31, 2024).
2. Settings come from `~/platform-data/platform.env` (outside the web root) or `ENV_FILE`, which must be owned by the shell user with no group or other bits. A `.env` in the code folder refuses startup. `APP_ENV` defaults to production.
3. The app refuses to start when debug is on, `APP_ENV` is not production or staging, either cookie is not HTTPS only, `SIGNUP_MODE` is not invite, or `SECRET_KEY` is missing, a known placeholder, or under 32 characters (staging and production configs refuse the same keys).
4. Staging and production set `REMEMBER_COOKIE_SECURE` along with `SESSION_COOKIE_SECURE`; the remember cookie is SameSite Lax everywhere.
5. Links never contain `dispatch.fcgi`. `.htaccess` redirects HTTP to https://platform.sourflour.org, sends HSTS, explicitly denies dotfiles, `.env`, `.db`, `.sqlite`, `.py` and `.git`, and serves only `dispatch.fcgi`.
6. SQLite file outside the web root is the database (see docs/deploy-dreamhost.md for why).
7. `tests/test_dreamhost_entry.py` covers 1 to 5 offline, with one failing-if-removed test per guard. `make check` stays green.
8. Deploys ship a `git archive` of the reviewed SHA. `flup` is pinned by hash.
9. The agent box cannot reach DreamHost over SSH, so the server pulls: `deploy/dreamhost/update.sh` (run once by Danny, then by cron) fetches only `refs/heads/main` over HTTPS with a read only GitHub token (fine grained, Contents: Read, one private repo dgabriner/platform-base-releases) from `~/platform-data/github-token` (regular file, owned by the user, mode 600, never in argv, environment, URL or log), deploys only an explicit SHA argument or the SHA in the pin file `~/platform-data/deploy-sha` (regular file, owned by the user, not group or world writable), which is Danny's deploy approval, never the tip of `main`; with neither it prints `no pin, nothing deployed`, changes nothing and exits nonzero. The SHA must be a full 40 character ancestor of the fetched `main`. It backs up the database, installs requirements and migrates before an atomic symlink swap, is a no op at the same SHA, and never overlaps itself. `tests/test_dreamhost_update.py` covers this against a local smart HTTP server with Basic auth.
