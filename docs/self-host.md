# Hosting it yourself, for free

The paid staging stack (web, worker, Postgres, auto deploy off) is `docs/deploy.md` and `render.yaml`. This page is the other path: one person, no bill, data that survives a restart. Nothing here turns auto deploy on, and nothing here deploys.

Checked October 9, 2026 against the vendors' own pages (linked below). Plans change. Read the page again before you rely on a price.

## Which free option

| Option | Keeps your data | Always on | Background worker | Fit for this app |
|---|---|---|---|---|
| PythonAnywhere free (Beginner) | Yes, SQLite on their disk | Web app stays up until the 1 month expiry; you must log in and extend it | No. New free accounts have no scheduled tasks and no always-on tasks | Simplest host that keeps SQLite. Steps below |
| Render free web + SQLite | No. The disk is wiped on spin-down, restart, and redeploy | Sleeps after 15 minutes with no traffic | No free worker, and a free web service cannot run a preDeployCommand | A demo you can throw away. Not a real database |
| Render free Postgres | Expires 30 days after creation, then it is deleted | The database does, until it expires | n/a | Not a place to keep data |
| Fly.io | Only if you add a volume, which is billed | New accounts have no ongoing free allowance | You would run it as a second Machine, billed | Trial only: 2 Machine hours or 7 days, whichever comes first. The cheapest always-on shared-cpu-1x with 256 MB in Ashburn is about $2.19 per 30 days, plus the volume |
| Oracle Cloud Always Free | Yes, on the VM's disk | Yes, while the account stays in the free tier | Yes, if you run `flask worker` yourself | A real VM (Ampere A1 up to 4 OCPU and 24 GB, or two small AMD VMs, subject to capacity). You patch the OS. More steps than PythonAnywhere. Ampere capacity is often unavailable |
| Home machine + Cloudflare Tunnel | Yes, the SQLite file stays on that machine | Only while the machine is on | Yes, a second process on the same machine | Free. No inbound port. You are the operator |
| DreamHost shared hosting | n/a | n/a | n/a | Not recommended. Passenger is not supported, so the old Python WSGI setup does not run there |

DreamHost's help page lists Passenger as not supported on their servers ([Supported and unsupported technologies](https://help.dreamhost.com/hc/en-us/articles/217141627-Supported-and-unsupported-technologies)). They removed it from shared hosting after March 31, 2024. Do not plan on `passenger_wsgi.py`. A DreamHost VPS where you run gunicorn yourself is a different, paid product.

Sources: [PythonAnywhere free accounts](https://help.pythonanywhere.com/pages/FreeAccountsFeatures/), [PythonAnywhere pricing](https://www.pythonanywhere.com/pricing/), [PythonAnywhere Flask](https://help.pythonanywhere.com/pages/Flask/), [Render free](https://render.com/docs/free), [Fly.io pricing](https://fly.io/docs/about/pricing/), [Fly.io free trial](https://fly.io/docs/about/free-trial/).

Render's paid staging blueprint is unchanged: auto deploy stays off, and this guide does not create a Render service.

## What you give up on the simplest free host

PythonAnywhere's free Beginner account (new accounts after January 2026) is one web app at `YOURNAME.pythonanywhere.com`, one web worker, 512 MB of disk, 100 CPU seconds, two consoles, and outbound internet only to an allowlist. There is no custom domain, no Postgres, no MySQL, and no cron. The web app expires after one month unless you log in and extend it. Community support only.

So on that account:

* Use SQLite. Do not point `DATABASE_URL` at a service the free account cannot reach.
* Leave `CONNECTOR_ALLOW_NETWORK=false` and `WORLDDATA_BROWSER_LIVE_FETCH=0`. Live FRED, EIA, and the other connectors need hosts that are not on the allowlist.
* Do not expect `flask worker` to run. Jobs stay queued. Alerts are not evaluated on a schedule. The web app still serves pages, settings, and `/health`.
* Install `requirements.txt` only. `requirements-dev.txt` pulls Playwright and will not fit the disk.
* Password reset is not emailed. Development prints the link to the process output. Production does not. Change it in Settings while signed in, or from a Bash console with `flask --app wsgi set-password you@example.com`.

## Step by step: PythonAnywhere free + SQLite

1. Create a Beginner (free) account at [pythonanywhere.com](https://www.pythonanywhere.com/). Confirm the email and open the dashboard.
2. On your own machine, zip the project without `.venv`, `.env`, `*.db`, and `backups/`. The box repo has no git remote, so a zip upload is the straightforward path. If you do have a clone URL, you can `git clone` it in a Bash console instead and skip the zip.
3. Files tab: upload the zip into `/home/YOURNAME/`. Open a Bash console:

```bash
cd ~
unzip platform-base.zip -d platform-base
cd ~/platform-base
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Use the newest Python they offer if it is 3.11 or newer. The printed line is your `SECRET_KEY`. Leave it in the console scrollback only long enough to paste it, then do not commit `.env`.

4. Edit `/home/YOURNAME/platform-base/.env` (Files tab, or `nano .env`). Set:

```bash
APP_ENV=production
SECRET_KEY=the-long-random-string
DATABASE_URL=sqlite:////home/YOURNAME/platform-base/hello.db
SIGNUP_MODE=invite
SCHEDULER_ENABLED=false
CONNECTOR_ALLOW_NETWORK=false
WORLDDATA_BROWSER_LIVE_FETCH=0
LOG_JSON=true
LOG_LEVEL=INFO
FORWARDED_ALLOW_IPS=*
```

`APP_ENV=production` turns on secure cookies and refuses to start without `SECRET_KEY`. It also refuses the seeded dev owner, so there is no default password on the public URL. `FORWARDED_ALLOW_IPS` is set because PythonAnywhere's proxy is the only client of the app. It lets the app see https. Do not set it on a machine that is exposed directly to the internet with no proxy in front. The app then trusts only `X-Forwarded-For` and `X-Forwarded-Proto` (never `-Host` or `-Prefix`). `PROXY_FOR_HOPS` (default 1) is how many proxies append to `X-Forwarded-For`; check it once on the real host by comparing `request.remote_addr` in the access log with your own IP, because rate limits key on that address.

5. Still in the console, venv active:

```bash
flask --app wsgi db upgrade
flask --app wsgi create-user you@example.com --role owner
```

`create-user` prompts for a password and does not print it. Sign-up stays invite-only.

6. Web tab: **Add a new web app**. Choose the manual configuration (not the Django quickstart). Pick the same Python version as the venv.
7. On the web app page, set the virtualenv to `/home/YOURNAME/platform-base/.venv`.
8. Open the WSGI configuration file and replace its contents with:

```python
import sys
path = "/home/YOURNAME/platform-base"
if path not in sys.path:
    sys.path.insert(0, path)
from wsgi import app as application
```

Do not call `app.run()`. The app loads `.env` from the project directory itself. `application` is the name PythonAnywhere imports.

9. Static files. The app serves `/static/` from `platform_app/core/static`. If the Web tab has a static mapping that points somewhere else, CSS will 404. Either delete that mapping, or point `/static/` at `/home/YOURNAME/platform-base/platform_app/core/static`.
10. Click **Reload** on the web app page.
11. Open `https://YOURNAME.pythonanywhere.com/health`. Expect HTTP 200 and `"dialect": "sqlite"`. Open `/status` for the same check in plain language. Sign in at `/login`.
12. Settings (linked from the nav) is where you change your name, email, timezone, password, and which apps show in the nav. Hiding an app does not delete its data.
13. Before the month is up, log in and extend the web app on the Web tab. An expired app is offline until you extend it. The SQLite file is still on the disk after that, but do not treat the free disk as the only copy.

## Backups on that host

From a Bash console, venv active, in the project directory:

```bash
flask --app wsgi backup
```

Download the file under `backups/` from the Files tab the same day. 512 MB does not leave room for many copies, and an expired web app is a bad place for the only backup. The restore drill is `docs/backups.md`. Short form, with the site idle:

```bash
flask --app wsgi restore backups/hello-db-YYYYMMDDTHHMMSSZ.sqlite --yes
```

Then Reload the web app and check `/health`.

A lost password, from the same console (production does not print reset links):

```bash
flask --app wsgi set-password you@example.com
```

## The other free options, in short

**Home machine and Cloudflare Tunnel.** Install the app the same way as local development (`python3 -m venv .venv`, `pip install -r requirements.txt`, `.env`, `flask db upgrade`, `flask create-user`). Run gunicorn on localhost only. Install `cloudflared` and a named tunnel to that port ([Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/)). The public name is https, so use `APP_ENV=production` and set `FORWARDED_ALLOW_IPS=127.0.0.1` because cloudflared on the same machine is the proxy. Keep the machine on. Run `flask worker` in a second terminal if you want jobs. Back up with `make backup` and copy the file off the machine.

**Oracle Cloud Always Free.** Create an Always Free VM, open only port 22 to your IP and port 443 if you terminate TLS on the VM, install Python 3.11 or newer, and run the same commands as the home machine under systemd. SQLite is enough to start. Postgres is possible if you install it yourself. You own the patches and the disk. This is the free option that can stay up when your laptop is closed. It is not the one to start with.

**Render free web.** Fine for a click-around that you are willing to lose. The filesystem is ephemeral, the service sleeps, and there is no free worker ([Render free](https://render.com/docs/free)). Do not put a real SQLite file there. The staging blueprint in this repo is the paid path and stays manual.
