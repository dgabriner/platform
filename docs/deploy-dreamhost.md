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
| `~/platform-data/github-token` | Read only GitHub token for dgabriner/platform-base-releases, `chmod 600`. Danny creates it; agents never hold it |
| `~/platform-data/deploy-sha` | The deploy approval: one full reviewed SHA that Danny writes. `update.sh` deploys only this SHA (or one typed on the command line) |
| `~/platform-data/backups/` | Database copies made before each switch |
| `~/platform-data/update.log` | One line per `update.sh` step. Never holds the token |

## One time setup (Danny, in the DreamHost panel)
1. **Websites, Add Website, Create a Subdomain**: `platform.sourflour.org`. Pick "Fully hosted", and create a **new user** (for example `platformsf`) with **Shell (SSH)** access. Skip all add ons. If the screen says "No domain found", start from the `sourflour.org` row under **Websites, Manage**, then **Add Subdomain**.
2. **DNS**: nothing to do when sourflour.org uses DreamHost name servers; the subdomain record is made for you. Wait until `platform.sourflour.org` answers (a few minutes to an hour).
3. **Secure Certificates**: add the free **Let's Encrypt** certificate for `platform.sourflour.org`.
4. **Shell login**: log in as the new user from a terminal you control. The agent box cannot reach DreamHost over SSH, so nothing is ever pushed to the server from the box and no box key is installed there; the server pulls instead (next section).

## Danny's one-time GitHub setup
The server pulls reviewed code from a private GitHub repository with a read only token. Two rules make this safe:
- Every push of reviewed `main` to that repository needs Danny's OK. Agents never push it on their own.
- The pin file `~/platform-data/deploy-sha` is the deploy approval. `update.sh` deploys only the SHA in that file (or a SHA typed on the command line). It never deploys the tip of `main`; with no pin it prints `no pin, nothing deployed`, changes nothing and exits nonzero. Cron only redeploys the pinned SHA, so pushing to GitHub alone never changes the site.

Steps:
1. Create the empty private repo dgabriner/platform-base-releases.
2. Create a fine-grained personal access token limited to that one repo, with Contents: Read only and an expiry date.
3. Save the token on the server as ~/platform-data/github-token with mode 600, using read -rs so it stays out of shell history.
4. Set PLATFORM_REPO_URL=https://github.com/dgabriner/platform-base-releases.git.
5. Write the reviewed SHA to ~/platform-data/deploy-sha.
6. Do the first manual run.
7. Add the cron line.

Commands for steps 3 to 7, on the server as the new user:
```
umask 077                                  # every file made below is private to this user
mkdir -p ~/platform-data && chmod 700 ~/platform-data
# 3. paste the token at the silent prompt, then press Enter
read -rs TOKEN && printf '%s\n' "$TOKEN" > ~/platform-data/github-token && unset TOKEN
chmod 600 ~/platform-data/github-token
# 4.
export PLATFORM_REPO_URL=https://github.com/dgabriner/platform-base-releases.git
# 5. the full 40 character SHA Platform Reviewer passed and Danny approved
echo <reviewed main sha> > ~/platform-data/deploy-sha
chmod 600 ~/platform-data/deploy-sha
# 6. copy deploy/dreamhost/update.sh at that SHA (from the GitHub web view) into ~/update-platform.sh
chmod 700 ~/update-platform.sh
~/update-platform.sh                       # first install: unpacks and links, skips pip and migrations
#    now finish the Install section below, then:
~/update-platform.sh                       # prints "already at <sha>; nothing to do"
rm ~/update-platform.sh                    # cron uses the reviewed copy inside the release
```
7. Cron (panel, **Cron Jobs**, every 15 minutes), one line for updates and one for jobs:
```
PLATFORM_REPO_URL=https://github.com/dgabriner/platform-base-releases.git ~/platform-base/deploy/dreamhost/update.sh
cd ~/platform-base && ENV_FILE=~/platform-data/platform.env ~/venv-platform/bin/flask --app wsgi jobs run
```

`update.sh` refuses to run unless `github-token` is a regular file owned by this user with mode 600, and unless `deploy-sha` is a regular file owned by this user that group and others cannot write. It sends the token only as the HTTP Basic password (user `x-access-token`, change it with `PLATFORM_GIT_USER`), read through `GIT_ASKPASS`, so it never shows in the command line, the remote URL or `update.log`. No agent ever sees or holds the token.

Why GitHub and not Cursor Origin: Origin, where `main` lives today, has no long lived read only token. Its Git HTTPS tokens come from an Origin App and expire within 15 minutes.

To deploy a new release later: once Danny has OK'd the push of reviewed `main` to dgabriner/platform-base-releases, write the new SHA into `~/platform-data/deploy-sha`. The next cron run deploys it. Two runs never overlap (a lock in `~/platform-data/update.lock`; a lock left by a dead run is cleared).

## Install (as the new user, between the two runs in step 6)
`update.sh` fetches only `refs/heads/main`, checks that the pinned SHA is a full 40 character SHA on that `main`, unpacks it with `git archive` into `~/releases/<sha>`, and swaps `~/platform-base` to it with an atomic rename. The server never receives a working folder. After the first run:
```
umask 077
python3 --version                          # 3.11 or newer, else install 3.13 as above
cd ~/platform-base
~/venv-platform/bin/pip install -r requirements.txt
~/venv-platform/bin/pip install --require-hashes -r deploy/dreamhost/requirements-dreamhost.txt
cp deploy/dreamhost/platform.env.example ~/platform-data/platform.env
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

## Safety built in
`dreamhost_wsgi.build_app()` defaults `APP_ENV` to production and reads settings only from `~/platform-data/platform.env` (or `ENV_FILE`). It refuses to start when:
- the settings file is missing, not owned by the shell user, or readable by group or others;
- the code folder holds a `.env` file;
- debug is on, or `APP_ENV` is not production or staging;
- the session or remember cookie is not HTTPS only, or sign-up is not invite only;
- `SECRET_KEY` is missing, a known placeholder in any case or with spaces around it (including the one in `platform.env.example`), or shorter than 32 characters once surrounding spaces are removed.

`.htaccess` redirects HTTP to `https://platform.sourflour.org`, sends HSTS, refuses dotfiles, settings, databases, source and `.git` paths, and serves nothing but `dispatch.fcgi`. Live data fetch stays off (`CONNECTOR_ALLOW_NETWORK=false`).

## Update and restart
Cron redeploys the pinned SHA every 15 minutes, which is a no op until Danny writes a new SHA into `~/platform-data/deploy-sha`. By hand: `~/platform-base/deploy/dreamhost/update.sh` (or with a SHA argument) with `PLATFORM_REPO_URL` set. The order is fixed: fetch `main`, check the SHA, unpack it, back up the database first (into `~/platform-data/backups/`, an SQLite online backup), install requirements, run `flask db upgrade` with `ENV_FILE` set and `umask 077`, and only then swap `~/platform-base` and `touch ~/platform.sourflour.org/dispatch.fcgi` so mod_fcgid starts fresh processes. If pip or the migration fails, the live link is left alone. Errors go to `~/logs/platform.sourflour.org/https/error.log`; update steps go to `~/platform-data/update.log`.

## Backup and rollback
`update.sh` backs up `platform.db` before every switch. For a manual backup: `cp ~/platform-data/platform.db ~/platform-data/backups/platform-$(date +%Y%m%d%H%M).db`. To roll back, write the previous SHA into `~/platform-data/deploy-sha` (cron then stays on it), run `update.sh`, copy the matching backup over `platform.db`, and touch `dispatch.fcgi`. Old folders in `~/releases/` can be removed by hand, never the one `~/platform-base` points at. To take the site down, rename `dispatch.fcgi`; the bakery sites are separate and unaffected.
