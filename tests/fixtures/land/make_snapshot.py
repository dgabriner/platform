"""Build a fake Land Intelligence snapshot (schema version 1) for tests.

Every value is clearly fake example data: made up names, example.test hosts, no real parcels.
Two profiles, three properties. One listing URL is javascript: and one note holds HTML, so the
tests can prove both are shown as plain text. The tables match schema-v1.json next to this file.

    python tests/fixtures/land/make_snapshot.py /tmp/land.sqlite   # writes a file by hand
"""
import json
import sqlite3
import sys

SCHEMA_SQL = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE properties_view (
  property_id TEXT NOT NULL, profile TEXT NOT NULL, rank INTEGER, name TEXT, county TEXT,
  score REAL, score_band TEXT, workbench_group TEXT, reasons_json TEXT, drive_minutes REAL,
  status TEXT, price REAL, acreage REAL, listing_links_json TEXT,
  PRIMARY KEY (property_id, profile));
CREATE TABLE dossier_view (
  property_id TEXT NOT NULL, profile TEXT NOT NULL, dossier_json TEXT NOT NULL,
  PRIMARY KEY (property_id, profile));
CREATE TABLE map_points (
  property_id TEXT NOT NULL, profile TEXT NOT NULL, lat REAL, lng REAL, label TEXT, score_band TEXT,
  PRIMARY KEY (property_id, profile));
CREATE TABLE notes (id INTEGER PRIMARY KEY, property_id TEXT NOT NULL, created_at TEXT, author TEXT, body TEXT);
CREATE TABLE states (property_id TEXT PRIMARY KEY, decision TEXT, updated_at TEXT);
CREATE TABLE research_tasks (id INTEGER PRIMARY KEY, property_id TEXT NOT NULL, title TEXT, status TEXT, updated_at TEXT);
CREATE TABLE listing_history (id INTEGER PRIMARY KEY, property_id TEXT NOT NULL, observed_at TEXT, status TEXT, price REAL, url TEXT);
"""

PROFILES = ("danny-default", "quiet-retreat")
PROPS = [
    # id, name, county, price, acreage, status, links, lat, lng
    ("ex-oak", "Example Oak Flat (fake)", "Example County", 410000.0, 22.0, "active",
     [{"label": "Example listing", "url": "https://listings.example.test/oak"}], 38.51, -122.21),
    ("ex-creek", "Example Creek Bend (fake)", "Sample County", 289000.0, 11.5, "pending",
     [{"label": "Bad link", "url": "javascript:alert(1)"}], 39.12, -121.61),
    ("ex-ridge", "Example Ridge View (fake)", "Example County", 199000.0, 6.0, "active",
     [{"label": "Example listing", "url": "http://listings.example.test/ridge"}], 38.91, -120.81),
]
# per profile: id -> (rank, score, band, group, drive)
SCORES = {
    "danny-default": {"ex-oak": (1, 82.5, "high", "Shortlist", 95.0),
                      "ex-creek": (2, 71.0, "medium", "Shortlist", 140.0),
                      "ex-ridge": (3, 55.0, "low", "Maybe later", 180.0)},
    "quiet-retreat": {"ex-ridge": (1, 88.0, "high", "Shortlist", 180.0),
                      "ex-creek": (2, 64.0, "medium", "Research", 140.0),
                      "ex-oak": (3, 60.0, "medium", "Research", 95.0)},
}
NOTE_HTML = "<script>alert('x')</script><b>bold claim</b> (fake note)"
META = {
    "schema_version": "1",
    "generated_at": "2026-10-20T16:41:00Z",
    "cli_sha": "0123456789abcdef0123456789abcdef01234567",
    "scoring_version": "example-scoring-1",
    "default_profile": "danny-default",
    "sha256": "0" * 64,
}


def build(path, *, schema_version="1", meta_overrides=None, rename=None) -> str:
    """Write the fake snapshot to ``path`` and return it. ``rename`` changes property names
    (used to prove a swapped file is picked up)."""
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA_SQL)
    for pid, name, county, price, acres, status, links, lat, lng in PROPS:
        name = (rename or {}).get(pid, name)
        for profile in PROFILES:
            rank, score, band, group, drive = SCORES[profile][pid]
            reasons = [f"Example reason for {profile} (fake)"]
            conn.execute("INSERT INTO properties_view VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (pid, profile, rank, name, county, score, band, group, json.dumps(reasons),
                          drive, status, price, acres, json.dumps(links)))
            dossier = {"summary": f"Fake dossier for {name}", "profile": profile,
                       "facts": {"acres": acres, "water": None, "zoning": "Example zoning (fake)",
                                 "flags": ["example flag", "<i>not markup</i>"]},
                       "sources": [{"name": "Example source", "url": "javascript:alert(2)"}]}
            conn.execute("INSERT INTO dossier_view VALUES (?,?,?)", (pid, profile, json.dumps(dossier)))
            conn.execute("INSERT INTO map_points VALUES (?,?,?,?,?,?)", (pid, profile, lat, lng, name, band))
        conn.execute("INSERT INTO states VALUES (?,?,?)", (pid, "watching", "2026-10-19"))
        conn.execute("INSERT INTO research_tasks (property_id, title, status, updated_at) VALUES (?,?,?,?)",
                     (pid, "Example task: call the county (fake)", "open", "2026-10-18"))
        conn.execute("INSERT INTO listing_history (property_id, observed_at, status, price, url) VALUES (?,?,?,?,?)",
                     (pid, "2026-10-01", status, price, links[0]["url"]))
    conn.execute("INSERT INTO notes (property_id, created_at, author, body) VALUES (?,?,?,?)",
                 ("ex-creek", "2026-10-17", "example", NOTE_HTML))
    conn.execute("INSERT INTO notes (property_id, created_at, author, body) VALUES (?,?,?,?)",
                 ("ex-oak", "2026-10-16", "example", "Plain fake note."))
    meta = dict(META, schema_version=schema_version, **(meta_overrides or {}))
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("properties_view", "dossier_view", "map_points", "notes", "states",
                        "research_tasks", "listing_history")}
    meta["row_counts"] = json.dumps(counts, sort_keys=True)
    conn.executemany("INSERT INTO meta VALUES (?, ?)", sorted(meta.items()))
    conn.commit()
    conn.close()
    return str(path)


if __name__ == "__main__":
    print(build(sys.argv[1]))
