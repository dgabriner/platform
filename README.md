# Hello, DB

A tiny Flask + SQLite "Hello World" app with a warm bakery palette.

## Features
- SQLite database at `hello.db` (created automatically on first run)
- `greetings` table (`id`, `name`, `message`, `created_at`) seeded with "Hello, world!"
- Home page: big greeting from the DB, form to add a greeting, list of the 10 most recent, visit counter (stored in the `counters` table)
- `GET /api/greetings` — JSON list of all greetings (+ visit count)
- `POST /greetings` — form or JSON (`{"name": "...", "message": "..."}`) to add a greeting

## Run
```bash
cd /workspace/hello-db
python3 -m venv .venv && .venv/bin/pip install flask   # first time only
.venv/bin/python app.py                                  # http://localhost:5055
```
Background:
```bash
nohup .venv/bin/python app.py > server.log 2>&1 &
```
Stop: `pkill -f "hello-db/app.py"` (or `kill <PID>`). Reset data: delete `hello.db`.

## Quick check
```bash
curl -s localhost:5055/ | grep '<h1>'
curl -s -X POST -d 'name=Ana&message=Hi there' localhost:5055/greetings
curl -s localhost:5055/api/greetings
```
