# Deploy to DreamHost shared hosting (platform.sourflour.org)

Risk tier: **T3** (deploy). Free: it runs on the Shared Unlimited plan Danny already pays for. Nothing here deploys by itself, and the bakery sites and `todo.sourflour.org` are never touched.

## Why FastCGI and not Passenger
DreamHost removed Passenger from shared plans on March 31, 2024, and its "Supported and unsupported technologies" page (checked Oct 2026) lists Passenger as not supported. A `passenger_wsgi.py` file would just be ignored. What still works on shared plans: Python scripts run by Apache, where a file ending in `.fcgi` runs under FastCGI (mod_fcgid). So the app runs as `dispatch.fcgi` with the `flup` FastCGI server, and `.htaccess` sends every request to it.

Fallback if flup ever breaks: plain CGI with the standard library's `wsgiref.handlers.CGIHandler` (see the note at the top of `deploy/dreamhost/dispatch.fcgi`). It works everywhere but starts one process per request, so pages are slower.

## Why SQLite
- It is already one of the two engines every `make check` runs, so nothing new to support.
- No database server, no driver to compile, no network hop. DreamHost MySQL lives on a separate host, and MySQL is not an engine this repo tests (migrations and job claims are written for Postgres and SQLite).
- One user, low traffic. The file lives in `~/platform-data/`, outside the web root, so it can never be downloaded.
- Limits: one writer at a time (fine for one person), and keep a single `flask jobs run` cron, never a long-running worker (DreamHost kills long-running processes on shared plans).

## Python version
SQLAlchemy 2.1 needs Python 3.11 or newer and the suite runs on 3.13. Check `python3 --version` on the server. If it is older than 3.11, install Python 3.13 under the shell user (no root needed), either way works:
- Quick: `curl -LsSf https://astral.sh/uv/install.sh | sh`, then `~/.local/bin/uv python install 3.13` and `~/.local/bin/uv venv -p 3.13 ~/venv-platform`.
- DreamHost's own guide, "Installing a custom version of Python 3" (build zlib, then Python, into `~/opt`), then `~/opt/python3.13/bin/python3 -m venv ~/venv-platform`.

## Files and layout
| Path | What |
|---|---|
| `deploy/dreamhost/dispatch.fcgi` | FastCGI entry, copied into the web root |
| `deploy/dreamhost/dreamhost_wsgi.py` | Builds the app and refuses unsafe settings |
| `deploy/dreamhost/htaccess.example` | HTTPS only, HSTS, denies dotfiles, `.env`, `.db`, `.sqlite`, `.py`, `.git` |
| `deploy/dreamhost/platform.env.example` | Settings template |
| `deploy/dreamhost/requirements-dreamhost.txt` | `flup`, pinned by hash |
| `deploy/dreamhost/update.sh` | Server side pull of the pinned reviewed SHA over HTTPS (run by hand once, then by cron) |

On the server:

| Path | What |
|---|---|
| `~/platform.sourflour.org/` | Web root. Only `dispatch.fcgi` and `.htaccess` |
| `~/platform-base` | Symlink to `~/releases/<sha>`, the reviewed `main` SHA unpacked from `git archive` |
| `~/releases/<sha>/` | One folder per deployed SHA, kept for rollback |
| `~/.platform-base-cache.git` | Bare git cache that `update.sh` fetches `main` into |
| `~/venv-platform/` | Python 3.13 virtualenv |
| `~/platform-data/platform.env` | Settings, `chmod 600`, owned by the shell user. Holds `SECRET_KEY` |
| `~/platform-data/platform.db` | SQLite database |
| `~/platform-data/github-token` | Read only GitHub token for SheepMiner/platform-base-releases, `chmod 600`. Danny saves it here; only Prime holds a copy (Danny's token exception), no other agent sees it |
| `~/platform-data/deploy-sha` | The deploy approval: one full reviewed SHA that Danny writes. `update.sh` deploys only this SHA (or one typed on the command line) |
| `~/platform-data/backups/` | Database copies made before each switch |
| `~/platform-data/update.log` | One line per `update.sh` step. Never holds the token |

## One time setup (Danny, in the DreamHost panel)
1. **Websites, Add Website, Create a Subdomain**: `platform.sourflour.org`. Pick "Fully hosted", and create a **new user** (for example `platformsf`) with **Shell (SSH)** access. Skip all add ons. If the screen says "No domain found", start from the `sourflour.org` row under **Websites, Manage**, then **Add Subdomain**.
2. **DNS**: nothing to do when sourflour.org uses DreamHost name servers; the subdomain record is made for you. Wait until `platform.sourflour.org` answers (a few minutes to an hour).
3. **Secure Certificates**: add the free **Let's Encrypt** certificate for `platform.sourflour.org`.
4. **Shell login**: log in as the new user from a terminal you control. The agent box cannot reach DreamHost over SSH, so nothing is ever pushed to the server from the box and no box key is installed there; the server pulls instead (next section).

## Danny's one-time GitHub setup
The server pulls reviewed code from a private GitHub repository with a read only token. These rules make this safe:
- The releases repository is SheepMiner/platform-base-releases (private). Owner is SheepMiner by Danny's choice (Oct 18, 2026). Do not change it without his OK. Prime created the repo at his request, and nothing gets pushed to it without Danny's OK. Rule: agents never create, push to or change it. `update.sh` has no default repo: it reads `PLATFORM_REPO_URL` only from `~/platform-data/platform.env` and refuses (REFUSED on stderr, exit 1, nothing changed, no latch) when the line is missing.
- Every push of reviewed `main` to that repository needs Danny's OK. Agents never push it on their own.
- Danny's token exception (Oct 18, 2026): On Oct 18, 2026, Danny asked Prime to create and hold two fine-grained tokens for SheepMiner/platform-base-releases, both expiring 2027-01-16 and stored mode 600 in ~/.secrets on the box. The read token is for the server. The push token has Contents and Workflows write, and only Prime uses it, only after Danny OKs each push. No other agent holds or uses either one, and only Danny writes deploy-sha.
- The pin file `~/platform-data/deploy-sha` is the deploy approval, and only Danny writes it. No agent writes `~/platform-data/deploy-sha`, not even after a reviewed pass. `update.sh` deploys only the SHA in that file (or a SHA typed on the command line). It never deploys the tip of `main` unless the pin is exactly `follow-main` (Follow mode, below); with no pin it prints `no pin, nothing deployed` to stderr, changes nothing and exits nonzero. Cron only redeploys the pinned SHA, so pushing to GitHub alone never changes the site.

Steps:
1. The repo SheepMiner/platform-base-releases exists (created by Prime at Danny's request).
2. Create a fine-grained personal access token limited to the one repo SheepMiner/platform-base-releases (resource owner SheepMiner), with Contents: Read only and an expiry date.
3. Save the token on the server as ~/platform-data/github-token with mode 600, using read -rs so it stays out of shell history.
4. Set PLATFORM_REPO_URL=https://github.com/SheepMiner/platform-base-releases.git in ~/platform-data/platform.env.
5. Write the reviewed SHA to ~/platform-data/deploy-sha.
6. Do the first manual run.
7. Add the cron line.

The first pin must be at or after the commit on `main` that merged pr13 (migrations 0035 and 0036). An earlier SHA lacks those migrations and the security hardening.

Commands for steps 3 to 7, on the server as the new user:
```
umask 077                                  # every file made below is private to this user
mkdir -p ~/platform-data && chmod 700 ~/platform-data
# 3. paste the token at the silent prompt, then press Enter
read -rs TOKEN && printf '%s\n' "$TOKEN" > ~/platform-data/github-token && unset TOKEN
chmod 600 ~/platform-data/github-token
# 4. the releases repo, read only from this file (update.sh has no default)
#    (adds the line only if it is not there yet, so running this twice is harmless)
grep -q '^PLATFORM_REPO_URL=' ~/platform-data/platform.env 2>/dev/null \
  || printf '%s\n' 'PLATFORM_REPO_URL=https://github.com/SheepMiner/platform-base-releases.git' >> ~/platform-data/platform.env
chmod 600 ~/platform-data/platform.env
# 5. only Danny writes this file: the full 40 character SHA Platform Reviewer passed and Danny approved
echo <reviewed main sha> > ~/platform-data/deploy-sha
chmod 600 ~/platform-data/deploy-sha
# 6. copy deploy/dreamhost/update.sh at that SHA (from the GitHub web view) into ~/update-platform.sh
chmod 700 ~/update-platform.sh
~/update-platform.sh                       # first install: unpacks and links, skips pip and migrations
#    now finish the Install section below, then:
~/update-platform.sh                       # quiet; update.log says "already at <sha>; nothing to do"
rm ~/update-platform.sh                    # cron uses the reviewed copy inside the release
```
7. Cron (panel, **Cron Jobs**). First check that the server has `flock`, which the jobs line needs (prints `flock ok`, or stops you here instead of cron mailing `flock: command not found` every 15 minutes):
```
command -v flock >/dev/null 2>&1 && echo "flock ok" \
  || echo "STOP: flock is missing; do not add the jobs tick line, tell Coder" >&2
```
On STOP, add only the update and backup lines below and leave the tick line out until Coder ships a tick lock that needs no `flock` (`update.sh` already falls back to a lock folder on its own). Then make sure `platform.env` names the backup folder (adds the line only if it is not there yet):
```
grep -q '^BACKUP_DIR=' ~/platform-data/platform.env \
  || printf '%s\n' "BACKUP_DIR=$HOME/platform-data/backups" >> ~/platform-data/platform.env
```
Then three cron entries. Every 15 minutes, one line for updates and one for jobs:
```
~/platform-base/deploy/dreamhost/update.sh >/dev/null
cd ~/platform-base && ENV_FILE=~/platform-data/platform.env flock -n ~/platform-data/jobs.lock ~/venv-platform/bin/flask --app wsgi jobs tick >>~/platform-data/jobs.log
```
Once a day (for example 03:30), the nightly backup, keeping the newest 14:
```
cd ~/platform-base && ENV_FILE=~/platform-data/platform.env ~/venv-platform/bin/flask --app wsgi backup --prefix nightly --keep 14 >>~/platform-data/backup.log
```
Routine output goes to `~/platform-data/update.log`, `jobs.log` and `backup.log`, so cron mails only when a line reaches stderr (REFUSED, FAILED, no pin, a crashed tick step, a failed backup). `jobs tick` enqueues due series refreshes, enqueues the nightly digest and the daily alert check once the local hour in `DISPLAY_TZ` reaches `NIGHTLY_HOUR` (once per local day, deduped), runs due jobs, and prints one line. `flock -n ~/platform-data/jobs.lock` skips a tick while the previous one still runs (silently, so no cron mail), and two ticks at once would still never run a job twice. `--keep` deletes only older `nightly-<utc stamp>.sqlite` files in `BACKUP_DIR` (ASCII digits only, and never the file it has just written); the `platform-*-before-*.db` copies `update.sh` makes there are never pruned by it (see Cleaning up old releases). Cron treats `%` as a new line: none of these lines has one, and if you add one (for example `date +%F`), write it as `\%`.
The cron line needs no repo URL: `update.sh` reads it from `platform.env`. Changing the repo needs Danny's OK; then only that line in `platform.env` changes.

`update.sh` refuses to run unless `PLATFORM_REPO_URL` is set in `platform.env` (the real file, owned by this user, exactly mode 600), `github-token` is a regular file owned by this user with mode 600, and unless `deploy-sha` is a regular file owned by this user that group and others cannot write. It sends the token only as the HTTP Basic password (user `x-access-token`, change it with `PLATFORM_GIT_USER`), read through `GIT_ASKPASS` with every stored credential helper switched off, so it never shows in the command line, the remote URL, a credential store or `update.log`. Under Danny's token exception above, only Prime holds the two tokens (on the box, for Danny); no other agent sees or holds either one, and on the server only `update.sh` reads the read token, from its own copy in `github-token`.

A stalled GitHub never holds the lock for long. git runs with no prompt (`GIT_TERMINAL_PROMPT=0`, stdin from `/dev/null`) and, once the connection is answering, gives up when less than 1 byte per second arrives for 120 seconds (`http.lowSpeedLimit` and `http.lowSpeedTime`). That limit does not cover an https server that accepts the connection and never answers the TLS handshake (curl would wait for its own 300 second connect timeout), or a server that trickles bytes, so `update.sh` also runs the fetch under `timeout -k 10` and stops it after 3 times the stall seconds: 360 seconds by default, with a KILL 10 seconds later if git is still running. Either way the fetch fails with "could not fetch main" (the second case adds "did not finish within N seconds"), nothing changes, the lock is released and the next cron run tries again. `update.sh` refuses to run if `timeout` (GNU coreutils) is missing.

The fetch runs in the background in its own process group (`setsid`), with the lock's file descriptor closed, and `update.sh` waits for it. TERM, INT (Ctrl-C) or HUP during a fetch stop that whole group at once and exit 1 within a second or two, with the lock released and no latch (nothing had changed yet). SIGKILL cannot be caught, so a killed run can leave the fetch running on its own; it never holds the lock, and the next run (with `flock` or with the `update.lock.d` fallback) first stops that orphaned fetch group, which is recorded in `~/platform-data/update.fetch` (pid and start time, so a reused pid is never signalled), and clears any git lock files it left in the cache before fetching again.

`PLATFORM_GIT_STALL_SECONDS` sets the stall seconds: a whole number from 1 to 9999, written as plain ASCII digits with no leading zero, sign, spaces or exponent. It is read from `platform.env` with the other settings, and a line there wins. Only when `platform.env` has no such line is the environment used (handy for one manual run), and only when neither has it is the default 120 used. An empty value in either place (`PLATFORM_GIT_STALL_SECONDS=` in the file, or an exported empty variable) is refused, never taken as 120. Raise it if a slow first fetch legitimately needs more than 3 times the stall seconds.

How `update.sh` reads `platform.env`: first it checks that the file is the real file (a symlink gets its own REFUSED), owned by this user and exactly mode 600, and only then reads any value. It reads `PLATFORM_REPO_URL` and `DATABASE_URL` with python-dotenv's `dotenv_values` from `~/venv-platform`, the same parser the app uses, so an inline `# comment`, quotes, `export` and `${HOME}` mean exactly what they mean to the app and to `flask db upgrade` (which runs with the same environment). Before the Install steps there is no venv yet; then a strict reader accepts only a plain `KEY=value` line and refuses anything else (comments, `${...}`, a repeated key) rather than guess. It reads `PLATFORM_GIT_STALL_SECONDS` the same way. Once a release is live, a venv without python-dotenv is refused.

Which database: `DATABASE_URL` comes only from `platform.env`, never from the environment it was started with. Once a release is live the line is required, since without it the app would use a database inside the release folder. The backup and the rollback check use that same database. SQLite needs an absolute path (`sqlite:////home/<user>/platform-data/platform.db`), and that file must exist: if it does not, the run is refused before anything changes, so a migration never runs without a backup. An empty, relative or unknown URL is refused, and so is `postgres://` (write `postgresql://`). The automatic backup covers SQLite only; with Postgres every deploy prints a reminder on stderr (so cron mails it) to take a `pg_dump` yourself first. Postgres is read in a read only transaction (checked with `SHOW transaction_read_only`) with a 10 second connect timeout.

Why GitHub and not Cursor Origin: Origin, where `main` lives today, has no long lived read only token. Its Git HTTPS tokens come from an Origin App and expire within 15 minutes.

To deploy a new release later: once Danny has OK'd the push of reviewed `main` to the releases repo, Danny writes the new SHA into `~/platform-data/deploy-sha`. The next cron run deploys it. Two runs never overlap: `update.sh` holds `flock` on `~/platform-data/update.lock` (where `flock` is missing it uses the folder `update.lock.d` with a pid file; an empty pid file counts as busy, so if a run died before writing it, delete `update.lock.d` by hand).

Follow mode (test site only, Danny's choice Dec 23, 2026): while platform.sourflour.org is a test site it tracks `main`. Danny writes the single line `follow-main` into `~/platform-data/deploy-sha` (same owner and mode rules as a SHA pin). Each cron run then fetches `main` and deploys its tip, so a merge to `main` is live within about 15 minutes. Everything else is unchanged: the commit must be on the fetched `main`, the database is backed up before pip and migrations, and a failed run writes the latch, so no later run deploys anything until Danny reads `update.log` and deletes `update.failed`. `follow-main` is read only from the pin file, never from an argument, and `--rollback` refuses it. To freeze the site (a demo, or before it stops being a test site), write a full SHA into the pin again; the next run stays on that SHA.

Switching the server to follow `main` (Danny, on the server; T3). The live release's own `update.sh` predates follow mode, so the first step pins a SHA:
1. Point the server at the repo where `main` now lives: set `PLATFORM_REPO_URL=https://github.com/dgabriner/platform.git` in `~/platform-data/platform.env` (edit the existing line; the file stays mode 600).
2. Make a fine-grained token on GitHub for the one repo `dgabriner/platform`, Contents: Read only, with an expiry date, and save it over `~/platform-data/github-token` with step 3 above. (The old releases-repo token expires 2027-01-16 anyway.)
3. Write the full SHA of the `main` commit that added follow mode into `~/platform-data/deploy-sha`, then run `~/platform-base/deploy/dreamhost/update.sh` by hand (or wait for cron) and check `update.log` says `switched to <that sha>`.
4. Write `follow-main` into `~/platform-data/deploy-sha`. From now on cron follows `main`.

Renewing the token: fine-grained tokens expire. Before the expiry date, make a new token with the same settings (one repo, Contents: Read only), then repeat step 3 to overwrite `~/platform-data/github-token`, and delete the old token on GitHub. When the token has expired, cron mails `REFUSED: could not fetch main`, and the live site keeps running on the pinned release.

Cleaning up old releases: each deploy adds a folder in `~/releases/`. Keep the live one (`readlink ~/platform-base`) and the one or two before it for rollback; remove older ones with `rm -rf ~/releases/<old sha>`. Old database copies in `~/platform-data/backups/` can be pruned the same way.

## Install (as the new user, between the two runs in step 6)
`update.sh` fetches only `refs/heads/main`, checks that the pinned SHA is a full 40 character SHA on that `main`, unpacks it with `git archive` into `~/releases/<sha>`, and swaps `~/platform-base` to it with an atomic rename. The server never receives a working folder. After the first run:
```
umask 077
python3 --version                          # 3.11 or newer, else install 3.13 as above
cd ~/platform-base
~/venv-platform/bin/pip install -r requirements.txt
~/venv-platform/bin/pip install --require-hashes -r deploy/dreamhost/requirements-dreamhost.txt
# append the example once (keeps the PLATFORM_REPO_URL line from step 4; a second run adds nothing)
grep -q '^SECRET_KEY=' ~/platform-data/platform.env \
  || cat deploy/dreamhost/platform.env.example >> ~/platform-data/platform.env
chmod 600 ~/platform-data/platform.env
# edit platform.env: DH_USER -> your user, SECRET_KEY -> output of:
~/venv-platform/bin/python -c "import secrets; print(secrets.token_urlsafe(48))"
export ENV_FILE=~/platform-data/platform.env
~/venv-platform/bin/flask --app wsgi db upgrade
~/venv-platform/bin/flask --app wsgi create-user danny@sourflour.org --role owner --name Danny
#   (prompts for Danny's password; type it, nothing is echoed or stored in history)
cp deploy/dreamhost/htaccess.example ~/platform.sourflour.org/.htaccess
sed "s/DH_USER/$USER/" deploy/dreamhost/dispatch.fcgi > ~/platform.sourflour.org/dispatch.fcgi
chmod 755 ~/platform.sourflour.org/dispatch.fcgi
chmod 644 ~/platform.sourflour.org/.htaccess
curl -sS https://platform.sourflour.org/health/live
```

After the first deploy, run starter-data once: `ENV_FILE=~/platform-data/platform.env ~/venv-platform/bin/flask --app wsgi starter-data` (from `~/platform-base`). It loads the four World Data theses and the commodity watchlist with real series ids and no prices (definitions only; live fetch stays off), labels every row "starter: research note Oct 2026", and a second run adds nothing as long as the starter rows are unchanged. Run it once: matching is by thesis title and commodity name, so after you rename or delete a starter thesis or commodity a rerun adds the original again. Apps run in registry order (commodities, then worlddata), and the app that fails may already have committed some rows (a failure at the 10th new series left 9 series and 8 commodities, and World Data had not started); running the same command again finishes it with no duplicates. Never run `flask seed` on the server: it writes fake and example rows. To show the same real content to brokerage members (the Explore tiles on the brokerage home), run it once more with `--workspace brokerage` after the brokerage workspace exists (it does once the first manager is made); the rows are copies in that workspace, the series stay shared, so the live pull below fills both.

## Turning on keyless live data (Danny, on the server)

The keyless sources (BLS CPI and unemployment, World Bank Pink Sheet, the EIA and Techmeme
RSS feeds) need no API key. Network fetch is off until you turn it on. As `platformsf`:

```
grep -q '^CONNECTOR_ALLOW_NETWORK=' ~/platform-data/platform.env || echo 'CONNECTOR_ALLOW_NETWORK=true' >> ~/platform-data/platform.env
chmod 600 ~/platform-data/platform.env
touch ~/platform.sourflour.org/dispatch.fcgi
cd ~/platform-base && ENV_FILE=~/platform-data/platform.env ~/venv-platform/bin/flask --app wsgi data schedule-catalog --resume
cd ~/platform-base && ENV_FILE=~/platform-data/platform.env ~/venv-platform/bin/flask --app wsgi data refresh-sources
crontab -l | grep 'jobs tick'
```

- `schedule-catalog` creates one daily schedule per keyless catalog series, the real World
  Data feeds, and schedules for real Commodities watchlist rows. Rows named "(fake)" are
  skipped. Running it again adds nothing. A keyed source (FRED, EIA, NASS) is skipped until
  its key is in `platform.env`; rerun the command after adding one.
- If the first line printed `network off`, the env line did not load: check the file, then
  rerun with `--resume`.
- `refresh-sources` does the first pull (a short history window). New schedules first run one
  day later, so do not skip this step. It should
  end with `0 failed`.
- The last line must print the jobs tick cron line from the install steps above. If it prints
  nothing, add that line first; nothing refreshes without it.
- After that, each 15 minute tick refreshes a series at most once a day and queues one feed
  poll per 15 minutes; each feed still waits its own interval (6h EIA, 2h Techmeme), and a
  failed feed waits a full interval before it is tried again. A failed pull keeps the data
  already stored.
- Demo feed rows (named "(demo fixture)") only ever read their offline fixture, and real
  rows never do. With network off a real feed polls 0 items.
- To turn it off, pause the schedules and real feeds first, then remove the env line:

```
cd ~/platform-base && ENV_FILE=~/platform-data/platform.env ~/venv-platform/bin/flask --app wsgi data schedule-catalog --pause
sed -i '/^CONNECTOR_ALLOW_NETWORK=/d' ~/platform-data/platform.env
touch ~/platform.sourflour.org/dispatch.fcgi
```

  To turn it back on, add the env line again and run `schedule-catalog --resume`. A schedule
  whose next run is already past is moved to one interval from then.

## Anonymous Brokerage (Danny, on the server, after the deploy that adds it)

The brokerage (`docs/specs/ab1-brokerage-prototype.md`) is the site's front page: `/` shows it and the older landing page lives at `/homebase`. Migration 0039 adds its tables during the normal `update.sh` run (after the automatic backup). Then, once:

1. Make yourself a manager. The command prompts for the mobile number, a name and a PIN (the PIN is hidden and asked twice), so none of them reach the shell history or a log:
```
cd ~/platform-base && ENV_FILE=~/platform-data/platform.env ~/venv-platform/bin/flask --app wsgi brokerage make-manager
```
2. Optional, for demos: six listings labeled Sample, owned by a sample seller that cannot sign in:
```
cd ~/platform-base && ENV_FILE=~/platform-data/platform.env ~/venv-platform/bin/flask --app wsgi brokerage sample-deals --yes
```
3. Optional: turn on document sharing in deal rooms. Add `BROKERAGE_UPLOAD_DIR=$HOME/platform-data/brokerage-uploads` (write the full path) and `BROKERAGE_PUBLIC_URL=https://platform.sourflour.org` to `~/platform-data/platform.env`, then `mkdir -m 700 ~/platform-data/brokerage-uploads`. Uploaded files are not inside the SQLite backup: copy that folder whenever you copy the database.

Sign in at `https://platform.sourflour.org/brokerage/login` with that phone and PIN, open Manage, and make a QR invite. Five wrong PINs in a row pause an account for 15 minutes; ten lock it until a manager unlocks it (Manage, Members). Run `make-manager` again with the same number to unlock yourself or set a new PIN.

## Safety built in
`dreamhost_wsgi.build_app()` defaults `APP_ENV` to production and reads settings only from `~/platform-data/platform.env` (or `ENV_FILE`). It refuses to start when:
- the settings file is missing, not owned by the shell user, or readable by group or others;
- the code folder holds a `.env` file;
- debug is on, or `APP_ENV` is not production or staging;
- the session or remember cookie is not HTTPS only, or sign-up is not invite only;
- `SECRET_KEY` is missing, a known placeholder in any case or with spaces around it (including the one in `platform.env.example`), or shorter than 32 characters once surrounding spaces are removed.

`.htaccess` redirects HTTP to `https://platform.sourflour.org`, sends HSTS, refuses dotfiles, settings, databases, source and `.git` paths, and serves nothing but `dispatch.fcgi`. Live data fetch stays off (`CONNECTOR_ALLOW_NETWORK=false`).

## Update and restart
Cron redeploys the pinned SHA every 15 minutes, which is a no op until Danny writes a new SHA into `~/platform-data/deploy-sha`. By hand: `~/platform-base/deploy/dreamhost/update.sh` (or with a SHA argument). The order is fixed: fetch `main`, check the SHA, unpack it, back up the database first (into `~/platform-data/backups/`, an SQLite online backup), install requirements, run `flask db upgrade` with `ENV_FILE` set and `umask 077`, and only then swap `~/platform-base` and `touch ~/platform.sourflour.org/dispatch.fcgi` so mod_fcgid starts fresh processes. A run at the SHA that is already live does nothing: no backup, no pip, no touch. Errors go to `~/logs/platform.sourflour.org/https/error.log`; update steps and pip and migration output go to `~/platform-data/update.log`. `GET /version` reports the deployed SHA from `APP_GIT_SHA` (exactly 40 hex) or the first line of the file named by `VERSION_FILE`. `update.sh` does not write that file yet (follow-up item on BOARD.md), so until it does, or one of the two is set in `platform.env`, Live reports `sha: null`, which means unknown.

From the box, `scripts/post_deploy_check.py` is the Live health and pin checker (`https://platform.sourflour.org`). It records `/health/live`, login HSTS, whether the pin is on box main, and other published paths, and writes reports under `/workspace/hello-db-status/health/`. A host HTTP 429 is recorded as THROTTLED, not as a generic app outage. In `--watch` mode a check that is QUIET or THROTTLED on 4 runs in a row (`RATE_LIMIT_ESCALATE_RUNS`; `deployed_sha` keeps its own `UNVERIFIED_BEST_ESCALATE_RUNS`, also 4) turns BLIND with the reason `not checked for N runs (host quiet window)`. It used to turn FAIL after 2 runs, which read as the site being down when it was our own quiet window or a DreamHost 429; that 2 run QUIET/THROTTLED to FAIL escalation is gone. BLIND still alerts: the first such run prints an ALERT and exits 1; later runs with the same signature print one `UNCHANGED` line (no new report) and still exit 1. A standing FAIL does the same. Empty output plus a nonzero exit is reserved for real errors. BLIND is never rolled up as PASS. Only a real answer from the host resets the streak: a 2xx, 3xx, or a 4xx other than 429. A timeout, a 429 or a 5xx never counts as answered, so those leave the streak alone. That includes `deployed_sha` when every version path times out or returns 5xx (it is UNVERIFIED with answered False, and does not post a change or clear a BLIND), a `status_page` 503, and `login_hsts` PASS on a 429 that still carries an HSTS header. The streak lives in `watch-state.json` under `rate_limit_streak`. A SKIPPED row, a transient failure (timeout, 5xx, host lock busy), a row that never got a verdict and another QUIET run leave it as it is. If the streak was already BLIND, a timeout or 5xx keeps the row BLIND (one `UNCHANGED` line, exit 1). A standing FAIL does the same when a later run is unanswered: a `deployed_sha` SHA-mismatch FAIL followed by a 5xx on every version path keeps FAIL in the signature, prints one `UNCHANGED` line and exits 1 (it used to print nothing and exit 0). A real content failure (for example `/health/live` answering 200 without `status ok`, or `/.env` answering 200 on a post-deploy run) is FAIL on the first run, BLIND or not. The overall line is BLIND when any check is BLIND, else QUIET when any check is QUIET or THROTTLED, never "PASS with UNVERIFIED"; the order is FAIL, then BLIND, then PENDING, then QUIET, then PASS with UNVERIFIED, then PASS. BLIND ranks above PENDING because it is a standing alert that has already lasted 4 runs, while PENDING is a first-run transient that has not alerted yet and shows in its own row anyway. `jobs_failed`, `data` and `scheduler` stay in the table when `/health` was skipped or not 200. Each run retries a 429 once after its capped Retry-After wait, but only for the first 2 throttled probes in that run; later 429s in the same run are THROTTLED at once with no wait. A host block whose Retry-After is over the 30 second cap is not retried at all (see the next section). In `--watch` mode only one run happens at a time (a lock file next to `watch-state.json`), and a run less than 20 minutes after the last watch run prints `watch SKIPPED` and sends no probes; `--force` overrides the 20 minute gap (not the lock), and `--min-watch-gap` changes it. The four refused-path probes (`/.env`, `/platform.db`, `/.git/`, `/.git/HEAD`) are off by default: no request is sent, and each row is SKIPPED (never counted as PASS or as UNVERIFIED) with the reason `not requested; run with --refused-probes=deploy after a deploy`. `--no-refused-probes` is still accepted and stays SKIPPED, so existing hourly callers keep working. The overall line names that skip (`PASS with SKIPPED`, or `PASS with UNVERIFIED and SKIPPED`; FAIL, BLIND, PENDING and QUIET still win and add `, refused probes skipped`). A watch summary that prints also adds `refused probes skipped, not checked`, but only when the overall string does not already say `refused probes skipped`, so those heads no longer say it twice. FAIL or BLIND then SKIPPED is CHANGED, not RECOVERED, and the watch exits 1: the path was not re-checked, so it is not a clean recovery. Hourly requests to `/.env` and `/.git/HEAD` from one IP look like a vulnerability scanner. `/.env` itself got a 429 in 23 of 44 reports with a 429 (Nov 18 to Nov 25 10:39 AM); it was the first throttled row in only 5 of them (`health_live` was first in 18). That scanner-shaped probes fed DreamHost's OverClassSpam score is a hypothesis, not a measured cause. Pass `--refused-probes=deploy` only on a post-deploy run. Even then, a host already probed in the last 60 minutes is SKIPPED again (the reason names the last send time); that skip is never PASS. The last-send time is stored per host in the host-lock `state.json` (`refused_probes_last`); recording one host never drops another. The cap is checked and the send recorded in one host-lock hold before the first refused-path probe (`reserve_refused_probes`), so a run that crashes mid-send still counts. The cap fails closed: only a truly absent `state.json` (first run) or a send 60 minutes old or more lets the probes go. Corrupt or unreadable state, a bad per-host value, a busy lock, or a last-send time past now plus 60 minutes skips them, and the SKIPPED row says why; a bad value is rewritten to now so the cap clears 60 minutes later. A last-send time in the future up to now plus 60 minutes (a clock step back) is capped. If no refused-path probe actually went out (quiet window or busy lock on every path), the reservation is undone. `--refused-probes=deploy` together with `--watch` is a usage error (exit 2), so the hourly watch cannot send them. Example (hourly watch): `/workspace/hello-db/scripts/run_checker_from_main.sh --pin-file /workspace/hello-db-status/health/pin.txt --watch`. Example (post-deploy): `/workspace/hello-db/scripts/run_checker_from_main.sh --pin-file /workspace/hello-db-status/health/pin.txt --refused-probes=deploy`. Run `--help` for the flags.

### Shared host lock (all these sites share one IP)
platform, bakery, staging, todo, www and the apex of sourflour.org, and victoriasf.com and www.victoriasf.com sit on one DreamHost shared host, and its blocker scores the box's single IP across all of them together. The state holds one quiet window, so a block seen on any host stops later probes to every host, including ones not in that list. `HOSTS` in `scripts/host_lock.py` is only the list used for the log's `group` field; it is not a gate, and a host that is not in `HOSTS` is still locked, not refused. A block answers HTTP 429 with `Retry-After: 300` and `copper-block-reason: OverClassSpam`, and any request made while it is on extends it. So every probe from the box goes through `scripts/host_lock.py`, with one state dir at `/workspace/hello-db-status/host-lock/` (`HOST_LOCK_DIR` overrides it, for tests only):
- one exclusive flock, so probes from different bots never overlap, and a 2 second gap between probes across every host the wrapper is asked to hit (`HOST_LOCK_MIN_GAP_S`);
- a quiet window: a 429 that carries `Retry-After` or `copper-block-reason` is a host block and sets the window to `max(Retry-After, time left)`, 300 seconds when Retry-After is missing or unreadable (the HTTP date form is read too), never more than 15 minutes (`QUIET_WINDOW_CAP_S`). While it is open nothing is sent, and callers report `QUIET: host quiet window until <time>`, which is not the same as the watch's `watch SKIPPED` or a THROTTLED 429;
- a plain JSON 429 with neither header is the bakery app's own limit (`client_error_api.php`, 20 a minute per session). It is recorded as app-only and opens no window.

`post_deploy_check.py` reports QUIET rows (counted like THROTTLED, so a window that stays open across 4 watch runs turns BLIND, not FAIL). For bakery and staging curls use `scripts/host_curl.sh <curl args>` instead of `curl`: same lock, gap and window, it records a 429 into the shared state, and it exits 110 when the window is open (nothing sent), 111 when the lock stayed busy past 120 seconds, 124 when curl ran past 90 seconds and was killed (it adds `--max-time 60` when you pass no `-m`/`--max-time`; 124 matches the hung-git code), 113 when the lock dir is unusable, 127 when curl or `HOST_CURL_BIN` cannot be executed (same code as when curl is not found), 2 on a usage error (no URL, or any `-D`/`--dump-header` form of your own, including clusters like `-sSD`), else curl's own code (any code under 100, including curl's 77 for a bad CA cert file). The checker waits at most 30 seconds for the lock, and after the first busy lock in a run it sends nothing more that run. Before sending a probe it write-tests the state (an atomic save of the current state); if that write fails, nothing is sent and the wrapper exits 113, including on a fresh process. After a failed state write, later probes in that process are also not sent. The state dir is 0700 and its files 0600. The box-wide probe lock file `lock` uses the same open helper as `callers.lock` and `callers.jsonl`: `lstat` plus `O_NOFOLLOW`, created mode 0600 and `fchmod` 0600 after open. A leftover `lock` we own that lacks owner read+write (0400, 0200 or 0000) is repaired to 0600 (`O_PATH | O_NOFOLLOW`, then chmod `/proc/self/fd/<fd>`) so the flock still works. A symlink at `lock` is refused (the target is not followed or chmod'd) and no probe is sent (`HostLockIOError`, the wrapper exits 113). The state dir is opened `O_DIRECTORY | O_NOFOLLOW` for every read and write: the 0700 tighten is an `fchmod` on that fd, and the `state.json` and `state.json.tmp` opens, the unlink and the rename go through `dir_fd`, so a dir swapped for a symlink after the `lstat` cannot move a write outside it. `state.json` is read with `lstat` plus `O_RDONLY | O_NOFOLLOW | O_NONBLOCK` and an `fstat` check. A symlink, FIFO or other non-regular file at `state.json` fails closed like the lock (`StateNotRegularError`, a `HostLockIOError`): no probe is sent and the wrapper exits 113. Corrupt JSON still reads as an empty state, plus a `state_corrupt_at` marker that caps refused-path probes for 60 minutes. `state.json.tmp` is unlinked if it already exists (a leftover symlink is removed, not followed) and then created with `O_CREAT | O_EXCL | O_NOFOLLOW`; `os.replace` onto `state.json` replaces a symlink at that name and does not write through the target. A symlink at the state dir path is refused (the target is not followed or chmod'd) and no probe is sent (`HostLockIOError`, the wrapper exits 113). `HOST_LOCK_DIR` still overrides the path, including in tests. A directory or FIFO at `lock`, `callers.lock`, `callers.jsonl` or `state.json` is refused at `lstat` before the open, so a FIFO cannot hang the process. A `quiet_set_at` more than 5 seconds in the future is treated as corrupt: the window is dropped, a note is kept in the state, and a one-line warning is printed to stderr. A set_at up to 5 seconds ahead is kept (clock skew). `python3 scripts/host_lock.py status` prints the window and the last 429, and exits 113 when the lock dir is unusable. Open bakery tabs in the box browser poll `build_id.php` every 5 minutes and on focus, which bypasses the lock, so bots should not leave bakery tabs open.

#### Clearing an unusable host-lock state
A SKIPPED or error row that ends with `see docs/deploy-dreamhost.md, Clearing an unusable host-lock state` means `state.json` in `/workspace/hello-db-status/host-lock/` is a symlink, a FIFO or another non-regular file, so every caller fails closed and sends nothing. There is no timed exit for this case on purpose: the checker cannot tell a mistake from a planted file, so a person looks first. To clear it:

1. Stop nothing and delete nothing. Never remove or move `lock`, `callers.lock` or `callers.jsonl`; the lock file is what keeps two callers apart.
2. Look at it: `ls -l /workspace/hello-db-status/host-lock/state.json`.
3. Move it aside, do not delete it: `mv /workspace/hello-db-status/host-lock/state.json /workspace/hello-db-status/host-lock/state.json.bad-$(date +%Y%m%d-%H%M)`.
4. Run `scripts/host_lock.py status`. It should print `no quiet window open` and exit 0. The next probe writes a fresh `state.json` (mode 0600).
5. A fresh state has no quiet window and no `refused_probes_last`. Wait 15 minutes after the last 429 before any probe, and before the next `--refused-probes=deploy` run check the moved file (if it was readable) and wait 60 minutes after its last refused-probes time for that host.

A `state.json` that is a regular file but holds bad JSON, or a refused-probes time that is not a finite positive number, is far in the future (more than 60 minutes ahead), NaN, infinite, negative, or too big for a float (a 400 digit integer, or any number of `1e300` or more), needs no operator: it is treated as corrupt, refused probes are capped, and the bad value is rewritten to now, so the cap clears by itself 60 minutes later. A quiet window field (`quiet_until`, `quiet_set_at`) that is such a number, or not a number at all, is dropped the same way as a `quiet_set_at` in the future: the window is cleared, one line `dropped quiet window; ... is not a usable number` goes to stderr, and a cleaned copy of the values is kept under `corrupt_quiet_dropped` (`at` is now; `quiet_until` and `quiet_set_at` are stored as plain finite numbers, so a usable one keeps its value and a bad one (NaN, infinite, a 400 digit integer, a string) is stored as `0.0`; `quiet_reason` is cut to 120 characters). The bad original is not kept there, so if you need to see it, read `state.json` before the next run rewrites it. `host_curl.sh` then sends its probe as normal; it no longer dies with a traceback. Other numeric fields (`last_probe_end`, `longest_retry_after_s`, the times in `last_host_block` and `last_app_429`) read as 0 when they are bad and are rewritten by the next probe or 429.

A refused-probes reservation that could not be released (the lock stayed busy through three tries) is written to `refused-release-pending.json` beside `state.json`. The next run undoes it under the lock before the cap check, so it is never reported as `last sent at`. Leave that file alone. Every read and write of it happens under its own small lock, `refused-release-pending.lock` beside it (not the probe lock, which is the thing that was busy), so two failed releases at once both keep their entry, and a run that is applying the file waits for a writer instead of deleting its new entry. Leave that lock file alone too.

If `refused-release-pending.lock` is not a regular file (a symlink, a FIFO or a directory), the code never opens it, follows it or waits on it: `_open_private` refuses it at lstat, so a FIFO cannot hang a run and a symlink target is not touched or chmod'd. What it does depends on the call (one probe per state against the code, Nov 28 2026; the symlink, FIFO and directory all behave the same except for the wording):

- A release that must be written to `refused-release-pending.json` (the probe lock stayed busy through three tries) cannot take the pending lock. It writes nothing, prints only `host_lock: refused-probes reservation kept (NotRegularFile: refused-release-pending.lock is a symlink; see docs/deploy-dreamhost.md, Clearing an unusable host-lock state)` (a FIFO or directory says `is not a regular file` in place of `is a symlink`) and the reservation stays in `state.json`. It does not also print `recorded as pending, the next run undoes it`. That host's refused probes are capped until 60 minutes after the reservation, so this one clears itself. No `refused-release-pending.json` exists afterwards.
- A reserve that finds `refused-release-pending.json` needs the pending lock to apply it, so it fails closed: `skipped; host lock state unusable (NotRegularFile: refused-release-pending.lock is a symlink; see docs/deploy-dreamhost.md, Clearing an unusable host-lock state), refused probes fail closed` (again `is not a regular file` for a FIFO or directory). This one has no timed exit. It stays until an operator clears the lock, and it leaves `refused-release-pending.json` as it is. `refused_probes_check` applies the pending file in memory without the pending lock, so it can say `not capped` while the reserve still refuses; the reserve is the gate before any send.
- A reserve with no `refused-release-pending.json`, `refused_probes_check` and `host_lock.py status` never touch the pending lock, so they work as normal (a reserve is still capped by a reservation that was kept).

To clear it: look first (`ls -ld /workspace/hello-db-status/host-lock/refused-release-pending.lock`), then move it aside (`mv /workspace/hello-db-status/host-lock/refused-release-pending.lock /workspace/hello-db-status/host-lock/refused-release-pending.lock.bad-$(date +%Y%m%d-%H%M)`). Moving it is safe here, unlike `lock`, because nothing can hold a flock on a symlink, FIFO or directory (it is never opened). If it is a regular file, leave it alone. Do not delete anything and do not touch `refused-release-pending.json`: the next reserve creates a fresh pending lock (mode 0600), applies the pending file under it (the undo is printed as `undid refused-probes reservation not released last run`) and deletes the pending file, so the reservation it covered is not counted as a send. Checked: after the move, the next reserve succeeded and the pending file was consumed in all three states.

A directory at `refused-release-pending.json` is an unusable pending path, and it needs a person. A release that cannot be written there keeps the reservation, and every refused-probes check and reserve then says `host lock state unusable (refused-release-pending.json is a directory, an unusable pending path; see docs/deploy-dreamhost.md, Clearing an unusable host-lock state), refused probes fail closed`. It never says `last sent at`, because nothing was sent. To clear it: look first (`ls -ld /workspace/hello-db-status/host-lock/refused-release-pending.json`), then move it aside (`mv /workspace/hello-db-status/host-lock/refused-release-pending.json /workspace/hello-db-status/host-lock/refused-release-pending.json.bad-$(date +%Y%m%d-%H%M)`). A reservation that was kept stays in `state.json`, so that host's refused probes stay capped until 60 minutes after it; that is the fail-closed side.

#### Who calls the hosts: the caller log
Every lock event adds one JSON line to `/workspace/hello-db-status/host-lock/callers.jsonl` (beside `state.json`, mode 0600). An event is a probe sent, or a probe skipped because the quiet window was open (`quiet`), the lock stayed busy (`busy`), the state dir could not be used (`io`), or curl could not be run (`exec`). Only calls that go through `host_lock.py` (so `host_curl.sh` and `post_deploy_check.py`) are logged. A plain `curl`, a browser or a web fetch never shows up here, so a host that is hit by those and not by the wrapper still looks quiet.

Fields: `ts` (Pacific time, ISO with offset) and `epoch`; `caller` with `script` (the running script), `pid`, `ppid`, `parent` (the parent process name from `/proc`) and `tag`; `host`; `group` (true when the host is in `HOSTS`; `HOSTS` only sets this field, it does not decide who is locked); `path` (no query string, no fragment, no `;params` per path segment so `/a;x=1/b/c` is logged as `/a/b/c`, 200 characters at most); `outcome` (`sent` or `skipped`) and `reason`; `status` (HTTP status, null when none was read); `copper_block_reason` and `retry_after`, only when the answer carried them, each cut to 80 characters. Cookies, auth headers, query strings and curl arguments are never logged. A secret in the URL path itself would be, so keep secrets out of paths.

Name yourself by setting `HOST_LOCK_CALLER` before the call, for example `HOST_LOCK_CALLER=ship-watch scripts/host_curl.sh -sS https://bakery.sourflour.org/`. `host_curl.sh` passes that value through with no default of its own: an empty tag is logged empty, and a whitespace-only tag is cleaned to underscores. `post_deploy_check.py` passes the tag to the lock and log calls and does not set `HOST_LOCK_CALLER` in the process environment. When the variable is unset, empty, or only whitespace, the logged tag is `post-deploy-check`, so the hourly checker shows up by name; a non-empty explicit value always wins (Prime's hourly watch sets `platform-watch`). The tag keeps only letters, digits and `. _ : -` (any other character becomes `_`) and is cut to 64 characters.

Reading it (needs `jq`):
- last 20 events: `tail -n 20 callers.jsonl | jq -c '[.ts,.caller.tag,.caller.parent,.host,.path,.outcome,.reason,.status]'`
- who sent how many probes: `jq -r 'select(.outcome=="sent") | .caller.script + " " + .caller.tag' callers.jsonl callers.jsonl.1 | sort | uniq -c | sort -rn`
- what came before a block: `jq -c 'select(.status==429)' callers.jsonl`, then read the lines just above it by `epoch`.

The log rotates to `callers.jsonl.1` at 1 MB (`CALLER_LOG_MAX_BYTES`) and keeps that one old file (a write that lands exactly at the cap stays in the live file; one more byte rotates first). Each line is one `O_APPEND` write under its own flock (`callers.lock`), so callers never tear each other's lines. `callers.lock` and `callers.jsonl` share one open helper: `lstat` plus `O_NOFOLLOW`, created mode 0600 and `fchmod` 0600 after open, so a strict umask cannot leave a new file 0400. An existing regular file we own that lacks owner read+write (a leftover 0400, 0200 or 0000 `callers.lock` or `callers.jsonl`) is repaired to 0600 before the write open (`O_PATH | O_NOFOLLOW`, then chmod `/proc/self/fd/<fd>`), so later events are still logged. A symlink at either path is refused (the line is dropped, the target is not followed or chmod'd, the caller is not crashed). The first time `callers.lock` stays busy, the write waits up to 2 seconds (`CALLER_LOG_LOCK_WAIT_S`) and then drops the line; later writes in that same process skip the wait and try once without blocking, so a stuck log lock cannot add 2 seconds per event (about 26 seconds per checker run). A successful lock acquire clears that busy flag, so a long-lived process waits again after a brief contention instead of dropping later lines. A failed log write (full disk, unwritable file, symlink, or log lock busy) prints one warning to stderr and nothing else changes: the probe still runs and the lock behaves as before.

Callers that must not stall (a crawl, a Webmaster check) should bound the lock wait. The default is 120 seconds, the checker uses 30 (`CHECKER_LOCK_WAIT`). From a shell put `--lock-wait SECONDS` first (`scripts/host_curl.sh --lock-wait 5 -sS https://todo.sourflour.org/`), or set `HOST_LOCK_WAIT_S`; the option wins. From Python pass `run_probe(host, fn, wait=5, path=...)`. A call that waits out its limit exits 111 and logs `busy`. Once a call holds the lock and the window is open, it exits 110 at once and logs `quiet`.

pip installs into the shared `~/venv-platform` before the swap, so for a short time the old release runs against the new release's packages. That is fine for the usual small upgrades. For a release that changes a major dependency, take the site down first (rename `dispatch.fcgi`), let the update run, then bring it back.

### When a run fails or is killed (the latch)
As soon as a run starts changing things (right before the backup), `update.sh` writes `~/platform-data/update.failed` (mode 600) with the SHA, the time and `step=<step> in-progress`, and rewrites the step as backup, pip, migrate and swap begin. Only full success deletes it. So a run that fails, is stopped with TERM, INT or HUP (the script stops its own pip, backup or migration together with every process it started, by signalling only that child's own process group, marks the step `failed`, prints a FAILED line to stderr for cron to mail, and exits 1), or is killed outright with SIGKILL always leaves the latch behind. Every later run, including `--rollback`, refuses with `REFUSED: an earlier run failed` until Danny has read `update.log`, fixed the cause (restoring the backup if the migration got part way), and deleted `update.failed`. A cron run that fires while a deploy is still going sees the lock and exits quietly; it never mistakes the in-progress latch for a failure. A failed fetch, a bad pin, a bad `DATABASE_URL` or a no op run at the same SHA never writes the latch, since nothing changed.

## Backup and rollback
`update.sh` backs up `platform.db` before every switch, into `~/platform-data/backups/platform-<time>-<pid>-before-<sha>.db`. For a manual backup: `cp ~/platform-data/platform.db ~/platform-data/backups/platform-$(date +%Y%m%d%H%M).db`.

A normal run cannot go back to an older release: it runs `flask db upgrade` with the old code, which fails with "Can't locate revision" once the database has newer migrations (the run then latches and the live site is untouched). Roll back with `--rollback`, which skips pip and migrations and only accepts a release already in `~/releases/` that is on `main`. Do it in this order:
1. Take the site down: `mv ~/platform.sourflour.org/dispatch.fcgi ~/platform.sourflour.org/dispatch.fcgi.off`.
2. Restore the backup taken before the bad release: `cp ~/platform-data/backups/platform-<time>-<pid>-before-<bad sha>.db ~/platform-data/platform.db`.
3. Pin the previous release (Danny only): `echo <previous sha> > ~/platform-data/deploy-sha`. If a failed run left `~/platform-data/update.failed`, delete it now.
4. Run `~/platform-base/deploy/dreamhost/update.sh --rollback <previous sha>`. It refuses unless that SHA is the pinned one. Before it swaps, it reads the live database's `alembic_version` (SQLite opened read only; a Postgres `DATABASE_URL` from `platform.env` is read through the venv's Python) and checks that the previous release has a migration file declaring that revision and no migration on top of it (the database must be at that release's head). If the backup was not restored (the database is still at a revision only the newer release has, or below the release's head), the database has no `alembic_version` table, or Postgres cannot be reached or logged into (its own message), it prints REFUSED on stderr, exits 1, changes nothing and does not write the latch.
5. Bring the site back up: `mv ~/platform.sourflour.org/dispatch.fcgi.off ~/platform.sourflour.org/dispatch.fcgi`, then `curl -sS https://platform.sourflour.org/health/live`.

Cron then stays on the pinned SHA. To take the site down for any reason, rename `dispatch.fcgi`; the bakery sites are separate and unaffected.


### Migration 0038 read-only pre-deploy counts

Before asking for deploy approval, Danny runs this SELECT on the server database
at revision 0037 and includes both counts in the decision pack. Do not run the
upgrade to obtain these counts. This query writes nothing.

Exact frozen demo seed names take precedence over URL overlap, so legacy RSS demos
keep their items and reseeding reuses them. REAL_FEEDS names stay real. A URL alone
never marks a demo: renamed RSS rows remain real, including those with legacy RSS
fixture items. Renamed browser rows require the distinct seed URL and kind, at least
one exact browser fixture item, and no other items. Empty URL-only browser rows
stay real. The browser fixture link itself is not deleted from real rows because
it is also the genuine page URL; cleanup deletes only the five exact RSS links.

```sql
WITH flag_candidates AS (
    SELECT f.id FROM wd_feeds f
    WHERE f.name NOT IN ('EIA Today in Energy', 'Techmeme')
      AND (f.name IN ('Techmeme (demo fixture)',
                        'EIA Today in Energy (demo fixture)',
                        'EIA Today in Energy page (browser fixture)')
        OR (f.url = 'https://www.eia.gov/todayinenergy/'
          AND f.kind = 'browser_page'
          AND NOT EXISTS (
              SELECT 1 FROM wd_news_items i WHERE i.feed_id = f.id
              AND (i.url <> 'https://www.eia.gov/todayinenergy/' OR i.url IS NULL))
          AND EXISTS (
              SELECT 1 FROM wd_news_items i WHERE i.feed_id = f.id
              AND i.url = 'https://www.eia.gov/todayinenergy/')))
)
SELECT (SELECT count(*) FROM flag_candidates) AS feeds_to_flag,
       (SELECT count(*) FROM wd_news_items i
        WHERE i.feed_id IN (SELECT id FROM wd_feeds)
          AND i.feed_id NOT IN (SELECT id FROM flag_candidates)
          AND i.url IN (
              'https://example.test/techmeme/oil-inventories',
              'https://example.test/techmeme/diesel-cracks',
              'https://example.test/eia/pet-status',
              'https://example.test/eia/diesel-update',
              'https://example.test/eia/brent-wti')) AS items_to_delete;
```
