# Deploy to DreamHost shared hosting (platform.sourflour.org)

Risk tier: **T3** (deploy). Free: it runs on the Shared Unlimited plan Danny already pays for. Nothing here deploys by itself, and the bakery sites and `todo.sourflour.org` are never touched.

## Why FastCGI and not Passenger
DreamHost removed Passenger from shared plans on March 31, 2024, and its "Supported and unsupported technologies" page (checked Oct 2026) lists Passenger as not supported. A `passenger_wsgi.py` file would just be ignored. What still works on shared plans: Python scripts run by Apache, where a file ending in `.fcgi` runs under FastCGI (mod_fcgid). So the app runs as `dispatch.fcgi` with the `flup` FastCGI server, and `.htaccess` sends every request to it.

## Why SQLite
- It is already one of the two engines every `make check` runs, so nothing new to support.
- No database server, no driver to compile, no network hop. DreamHost MySQL lives on a separate host, and MySQL is not an engine this repo tests (migrations and job claims are written for Postgres and SQLite).
- One user, low traffic. The file lives in `~/platform-data/`, outside the web root, so it can never be downloaded.
- Limits: one writer at a time (fine for one person), and keep a single `flask jobs run` cron, never a long-running worker (DreamHost kills long-running processes on shared plans).

## Python version
SQLAlchemy 2.1 needs Python 3.11 or newer and the suite runs on 3.13. Check `python3 --version` on the server. If it is older than 3.11, install Python 3.13 under the shell user (no root needed), either way works:
- Quick: `curl -LsSf https://astral.sh/uv/install.sh | sh`, then `~/.local/bin/uv python install 3.13` and `~/.local/bin/uv venv -p 3.13 ~/venv-platform`.
- DreamHost's own guide, "Installing a custom version of Python 3" (build zlib, then Python, into `~/opt`), then `~/opt/python3.13/bin/python3 -m venv ~/venv-platform`.

## Layout on the server
| Path | What |
|---|---|
| `~/platform.sourflour.org/` | Web root. Only `dispatch.fcgi` and `.htaccess` |
| `~/platform-base/` | The code (this repo at a reviewed `main` SHA) |
| `~/venv-platform/` | Python 3.13 virtualenv |
| `~/platform-data/platform.env` | Settings, `chmod 600`. Holds `SECRET_KEY` |
| `~/platform-data/platform.db` | SQLite database |

## One time setup (Danny, in the DreamHost panel)
1. **Websites, Add Website, Create a Subdomain**: `platform.sourflour.org`. Pick "Fully hosted", and create a **new user** (for example `platformsf`) with **Shell (SSH)** access. Skip all add ons. If the screen says "No domain found", start from the `sourflour.org` row under **Websites, Manage**, then **Add Subdomain**.
2. **DNS**: nothing to do when sourflour.org uses DreamHost name servers; the subdomain record is made for you. Wait until `platform.sourflour.org` answers (a few minutes to an hour).
3. **Secure Certificates**: add the free **Let's Encrypt** certificate for `platform.sourflour.org`.
4. Let the agent box in with a key, not a shared password. The panel has no key upload, so either log in once yourself and append the box's public key to `~/.ssh/authorized_keys` (folder `chmod 700`, file `chmod 600`), or hand the new user's password over once in a secure box so the agent installs the key and never uses the password again.

## Install (over SSH as the new user)
```
python3 --version                          # 3.11 or newer, else install 3.13 as above
mkdir -p ~/platform-data && chmod 700 ~/platform-data
# copy the repo to ~/platform-base (scp or rsync from the box)
~/venv-platform/bin/pip install -r ~/platform-base/requirements-dreamhost.txt
cp ~/platform-base/deploy/dreamhost/platform.env.example ~/platform-data/platform.env
chmod 600 ~/platform-data/platform.env
# edit platform.env: DH_USER -> your user, SECRET_KEY -> output of:
~/venv-platform/bin/python -c "import secrets; print(secrets.token_urlsafe(48))"
cd ~/platform-base
export ENV_FILE=~/platform-data/platform.env
~/venv-platform/bin/flask --app wsgi db upgrade
~/venv-platform/bin/flask --app wsgi create-user --help   # make Danny's owner account
cp deploy/dreamhost/htaccess.example ~/platform.sourflour.org/.htaccess
sed "s/DH_USER/$USER/" deploy/dreamhost/dispatch.fcgi > ~/platform.sourflour.org/dispatch.fcgi
chmod 755 ~/platform.sourflour.org/dispatch.fcgi
curl -sS https://platform.sourflour.org/health/live
```

Optional cron (panel, **Cron Jobs**, every 15 minutes) to run due jobs and data refreshes:
`cd ~/platform-base && ENV_FILE=~/platform-data/platform.env ~/venv-platform/bin/flask --app wsgi jobs run`

## Safety built in
`dreamhost_wsgi.build_app()` defaults `APP_ENV` to production, reads settings only from `~/platform-data/platform.env` (or `ENV_FILE`), and refuses to start when debug is on, cookies are not HTTPS only, sign-up is not invite only, or `SECRET_KEY` is missing. `.htaccess` redirects HTTP to HTTPS and serves nothing but `dispatch.fcgi`. Live data fetch stays off (`CONNECTOR_ALLOW_NETWORK=false`).

## Update and restart
Copy the new code over `~/platform-base`, run `flask db upgrade` with `ENV_FILE` set, then `touch ~/platform.sourflour.org/dispatch.fcgi` so mod_fcgid starts fresh processes. Errors go to `~/logs/platform.sourflour.org/https/error.log`.

## Backup and rollback
Before each update: `cp ~/platform-data/platform.db ~/platform-data/platform-$(date +%Y%m%d%H%M).db`. To roll back, put the previous code back and copy that file over `platform.db`. To take the site down, rename `dispatch.fcgi`; the bakery sites are separate and unaffected.
