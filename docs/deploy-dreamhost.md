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

On the server:

| Path | What |
|---|---|
| `~/platform.sourflour.org/` | Web root. Only `dispatch.fcgi` and `.htaccess` |
| `~/platform-base` | Symlink to `~/releases/<sha>`, the reviewed `main` SHA unpacked from `git archive` |
| `~/venv-platform/` | Python 3.13 virtualenv |
| `~/platform-data/platform.env` | Settings, `chmod 600`, owned by the shell user. Holds `SECRET_KEY` |
| `~/platform-data/platform.db` | SQLite database |

## One time setup (Danny, in the DreamHost panel)
1. **Websites, Add Website, Create a Subdomain**: `platform.sourflour.org`. Pick "Fully hosted", and create a **new user** (for example `platformsf`) with **Shell (SSH)** access. Skip all add ons. If the screen says "No domain found", start from the `sourflour.org` row under **Websites, Manage**, then **Add Subdomain**.
2. **DNS**: nothing to do when sourflour.org uses DreamHost name servers; the subdomain record is made for you. Wait until `platform.sourflour.org` answers (a few minutes to an hour).
3. **Secure Certificates**: add the free **Let's Encrypt** certificate for `platform.sourflour.org`.
4. **Key only access**: log in once as the new user and add the agent box's public key (`grokbot-box-platformsf`) to `~/.ssh/authorized_keys`, with the folder at `chmod 700` and the file at `chmod 600`. The agent connects with that key only. Any password based route would need Danny's explicit, written exception recorded in this doc first.

## Install (agent box, then over SSH as the new user)
Ship exactly the reviewed SHA, never a working folder. On the box:
```
SHA=<reviewed main sha>
git -C /workspace/hello-db archive --format=tar "$SHA" \
  | ssh -i ~/.ssh/platformsf_ed25519 platformsf@platform.sourflour.org \
      "mkdir -p ~/releases/$SHA && tar -x -C ~/releases/$SHA && ln -sfn ~/releases/$SHA ~/platform-base"
```
Then on the server:
```
umask 077                                  # every file made below is private to this user
python3 --version                          # 3.11 or newer, else install 3.13 as above
mkdir -p ~/platform-data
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

Optional cron (panel, **Cron Jobs**, every 15 minutes) to run due jobs and data refreshes:
`cd ~/platform-base && ENV_FILE=~/platform-data/platform.env ~/venv-platform/bin/flask --app wsgi jobs run`

## Safety built in
`dreamhost_wsgi.build_app()` defaults `APP_ENV` to production and reads settings only from `~/platform-data/platform.env` (or `ENV_FILE`). It refuses to start when:
- the settings file is missing, not owned by the shell user, or readable by group or others;
- the code folder holds a `.env` file;
- debug is on, or `APP_ENV` is not production or staging;
- the session or remember cookie is not HTTPS only, or sign-up is not invite only;
- `SECRET_KEY` is missing, a known placeholder (including the one in `platform.env.example`), or shorter than 32 characters.

`.htaccess` redirects HTTP to `https://platform.sourflour.org`, sends HSTS, refuses dotfiles, settings, databases, source and `.git` paths, and serves nothing but `dispatch.fcgi`. Live data fetch stays off (`CONNECTOR_ALLOW_NETWORK=false`).

## Update and restart
Ship the new reviewed SHA with the same `git archive` command (it repoints `~/platform-base`), back up the database (below), run `flask db upgrade` with `ENV_FILE` set and `umask 077`, then `touch ~/platform.sourflour.org/dispatch.fcgi` so mod_fcgid starts fresh processes. Errors go to `~/logs/platform.sourflour.org/https/error.log`.

## Backup and rollback
Before each update: `cp ~/platform-data/platform.db ~/platform-data/platform-$(date +%Y%m%d%H%M).db`. To roll back, `ln -sfn ~/releases/<previous sha> ~/platform-base`, copy that backup over `platform.db`, and touch `dispatch.fcgi`. To take the site down, rename `dispatch.fcgi`; the bakery sites are separate and unaffected.
