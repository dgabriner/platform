"""Hello World Flask app backed by SQLite (hello.db)."""
import os
import sqlite3
from datetime import datetime, timezone

from flask import Flask, g, jsonify, redirect, render_template_string, request, url_for

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "hello.db")

app = Flask(__name__)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def init_db():
    con = sqlite3.connect(DB_PATH)
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS greetings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS counters (
            key TEXT PRIMARY KEY,
            value INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    if con.execute("SELECT COUNT(*) FROM greetings").fetchone()[0] == 0:
        con.execute(
            "INSERT INTO greetings (name, message, created_at) VALUES (?, ?, ?)",
            ("World", "Hello, world!", now_iso()),
        )
    con.execute("INSERT OR IGNORE INTO counters (key, value) VALUES ('visits', 0)")
    con.commit()
    con.close()


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hello, DB</title>
<style>
  :root {
    --cream: #fbf5ec; --crust: #c8813f; --crust-dark: #9c5a24;
    --cocoa: #4a2f1f; --flour: #fffdf9; --butter: #f3dfb6; --muted: #8a6f5c;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: "Segoe UI", system-ui, -apple-system, Helvetica, Arial, sans-serif;
    background: radial-gradient(circle at 20% 0%, #fff7e8 0, var(--cream) 45%, #f4e6d2 100%);
    color: var(--cocoa); min-height: 100vh;
  }
  .wrap { max-width: 980px; margin: 0 auto; padding: 48px 24px 64px; }
  header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 28px; }
  .brand { font-weight: 700; letter-spacing: .08em; text-transform: uppercase; font-size: 13px; color: var(--crust-dark); }
  .badge { background: var(--flour); border: 1px solid var(--butter); border-radius: 999px;
           padding: 8px 16px; font-size: 14px; color: var(--muted); box-shadow: 0 2px 8px rgba(74,47,31,.06); }
  .badge b { color: var(--crust-dark); font-size: 16px; }
  .hero { background: linear-gradient(135deg, var(--crust) 0%, var(--crust-dark) 100%); color: var(--flour);
          border-radius: 24px; padding: 56px 40px; text-align: center; box-shadow: 0 18px 40px rgba(156,90,36,.25); }
  .hero h1 { font-family: Georgia, "Times New Roman", serif; font-size: clamp(40px, 7vw, 76px);
             margin: 0 0 12px; line-height: 1.05; }
  .hero p { margin: 0; opacity: .85; font-size: 16px; }
  .grid { display: grid; grid-template-columns: 1fr 1.2fr; gap: 24px; margin-top: 28px; }
  @media (max-width: 760px) { .grid { grid-template-columns: 1fr; } }
  .card { background: var(--flour); border: 1px solid var(--butter); border-radius: 18px; padding: 26px;
          box-shadow: 0 6px 20px rgba(74,47,31,.06); }
  .card h2 { margin: 0 0 16px; font-size: 18px; font-family: Georgia, serif; }
  label { display: block; font-size: 13px; font-weight: 600; color: var(--muted); margin: 12px 0 6px; }
  input, textarea { width: 100%; padding: 12px 14px; border: 1px solid #e6d3b3; border-radius: 10px;
                    font: inherit; background: #fffaf2; color: var(--cocoa); }
  input:focus, textarea:focus { outline: none; border-color: var(--crust); box-shadow: 0 0 0 3px rgba(200,129,63,.2); }
  textarea { resize: vertical; min-height: 84px; }
  button { margin-top: 16px; width: 100%; padding: 13px; border: 0; border-radius: 10px; font: inherit;
           font-weight: 700; color: var(--flour); background: var(--crust); cursor: pointer; transition: background .15s; }
  button:hover { background: var(--crust-dark); }
  .err { color: #a3361f; font-size: 14px; margin-top: 10px; }
  ul { list-style: none; margin: 0; padding: 0; }
  li { padding: 14px 0; border-bottom: 1px dashed #ead9bd; }
  li:last-child { border-bottom: 0; }
  .msg { font-size: 16px; }
  .meta { font-size: 12px; color: var(--muted); margin-top: 4px; }
  .meta b { color: var(--crust-dark); }
  footer { text-align: center; margin-top: 36px; font-size: 13px; color: var(--muted); }
  footer a { color: var(--crust-dark); }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="brand">&#127838; Hello, DB</div>
    <div class="badge">Visits: <b>{{ visits }}</b></div>
  </header>

  <section class="hero">
    <h1>{{ featured.message }}</h1>
    <p>&mdash; {{ featured.name }} &middot; greeting #{{ featured.id }} from SQLite</p>
  </section>

  <div class="grid">
    <section class="card">
      <h2>Add a greeting</h2>
      <form method="post" action="{{ url_for('add_greeting') }}">
        <label for="name">Your name</label>
        <input id="name" name="name" maxlength="60" placeholder="e.g. Daniel" required>
        <label for="message">Message</label>
        <textarea id="message" name="message" maxlength="280" placeholder="Say something warm..." required></textarea>
        {% if error %}<div class="err">{{ error }}</div>{% endif %}
        <button type="submit">Bake it into the database</button>
      </form>
    </section>

    <section class="card">
      <h2>Recent greetings</h2>
      <ul>
        {% for gr in recent %}
        <li><div class="msg">{{ gr.message }}</div>
            <div class="meta"><b>{{ gr.name }}</b> &middot; {{ gr.created_at }} UTC</div></li>
        {% endfor %}
      </ul>
    </section>
  </div>

  <footer>Flask + SQLite &middot; <a href="{{ url_for('api_greetings') }}">/api/greetings</a></footer>
</div>
</body>
</html>"""


def render_home(error=None):
    db = get_db()
    db.execute("UPDATE counters SET value = value + 1 WHERE key = 'visits'")
    db.commit()
    visits = db.execute("SELECT value FROM counters WHERE key = 'visits'").fetchone()[0]
    featured = db.execute("SELECT * FROM greetings ORDER BY id ASC LIMIT 1").fetchone()
    recent = db.execute("SELECT * FROM greetings ORDER BY id DESC LIMIT 10").fetchall()
    return render_template_string(PAGE, visits=visits, featured=featured, recent=recent, error=error)


@app.get("/")
def home():
    return render_home()


@app.post("/greetings")
def add_greeting():
    data = request.get_json(silent=True) if request.is_json else request.form
    name = (data.get("name") or "").strip()[:60]
    message = (data.get("message") or "").strip()[:280]
    if not name or not message:
        if request.is_json:
            return jsonify(error="name and message are required"), 400
        return render_home(error="Please fill in both name and message."), 400
    db = get_db()
    cur = db.execute(
        "INSERT INTO greetings (name, message, created_at) VALUES (?, ?, ?)",
        (name, message, now_iso()),
    )
    db.commit()
    if request.is_json:
        row = db.execute("SELECT * FROM greetings WHERE id = ?", (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    return redirect(url_for("home"))


@app.get("/api/greetings")
def api_greetings():
    db = get_db()
    rows = db.execute("SELECT * FROM greetings ORDER BY id DESC").fetchall()
    visits = db.execute("SELECT value FROM counters WHERE key = 'visits'").fetchone()[0]
    return jsonify(count=len(rows), visits=visits, greetings=[dict(r) for r in rows])


init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5055)))
