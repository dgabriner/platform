"""Read only access to the Land Intelligence snapshot (docs/specs/land-view.md).

The snapshot is a SQLite file the box exports (schema version 1). This module opens it with
the stdlib sqlite3 driver and the URI ``file:<path>?mode=ro&immutable=1``, never through
SQLAlchemy and never against platform.db. Each request opens its own connection, so a new file
swapped in with os.replace is seen on the next request and never blocks a reader.

Everything here selects and sorts exported values. Nothing computes a score.
"""
import logging
import os
import sqlite3
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

from flask import current_app

from platform_app.core.numbers import loads_finite

log = logging.getLogger(__name__)

KNOWN_SCHEMA_VERSIONS = ("1",)
DEFAULT_PATH = "~/platform-data/land/current.sqlite"
PT = ZoneInfo("America/Los_Angeles")
REQUIRED_TABLES = ("meta", "properties_view", "dossier_view", "map_points", "notes", "states",
                   "research_tasks", "listing_history")

# Query arg -> exported column. Only these names ever reach SQL as identifiers.
SORT_COLUMNS = {
    "rank": "rank", "score": "score", "drive": "drive_minutes", "price": "price",
    "acres": "acreage", "name": "name", "county": "county", "status": "status",
}
LIST_COLUMNS = ("property_id", "profile", "rank", "name", "county", "score", "score_band",
                "workbench_group", "reasons_json", "drive_minutes", "status", "price", "acreage",
                "listing_links_json")
MAX_ROWS = 500
MAX_COMPARE = 6
MAX_KEY_LENGTH = 512  # property keys are opaque text (parcel keys, property:<id>, ...)
# Keys the dossier path route cannot reach (other page names, or slashes Werkzeug collapses).
RESERVED_KEYS = frozenset({"map", "compare"})


def key_is_routable(key) -> bool:
    """True when /land/<key> reaches the dossier: non-empty text up to MAX_KEY_LENGTH, not
    starting with '/', without '//', no '.' or '..' path segment (browsers rewrite those), and
    not a page name. The import refuses every other key."""
    if not isinstance(key, str) or not 0 < len(key) <= MAX_KEY_LENGTH:
        return False
    if key.startswith("/") or "//" in key or key in RESERVED_KEYS:
        return False
    return not any(seg in (".", "..") for seg in key.split("/"))


class SnapshotMissing(Exception):
    """No snapshot file at LAND_SNAPSHOT_PATH."""


class SnapshotUnsupported(Exception):
    """The file is there but is not a schema this code knows (or not a usable SQLite file)."""


def snapshot_path() -> str:
    """LAND_SNAPSHOT_PATH with ~ expanded. Empty means no snapshot (the testing default)."""
    raw = (current_app.config.get("LAND_SNAPSHOT_PATH") or "").strip()
    return os.path.abspath(os.path.expanduser(raw)) if raw else ""


def snapshot_exists() -> bool:
    path = snapshot_path()
    return bool(path) and os.path.isfile(path)


def connect(path: str) -> sqlite3.Connection:
    """Open ``path`` read only and immutable. Any write raises sqlite3.OperationalError."""
    uri = f"file:{quote(path, safe='/')}?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def _read_meta(conn) -> dict:
    return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta")}


class Snapshot:
    """One open snapshot for one request. Use as a context manager."""

    def __init__(self, conn, meta):
        self.conn = conn
        self.meta = meta

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.conn.close()

    # --- meta ----------------------------------------------------------------------------
    @property
    def generated_at_pt(self) -> str:
        return format_pt(self.meta.get("generated_at"))

    @property
    def cli_short_sha(self) -> str:
        return (self.meta.get("cli_sha") or "unknown")[:7]

    def profiles(self) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT DISTINCT profile FROM properties_view ORDER BY profile")]

    def pick_profile(self, wanted: str | None) -> str | None:
        names = self.profiles()
        if wanted in names:
            return wanted
        default = self.meta.get("default_profile")
        return default if default in names else (names[0] if names else None)

    def property_count(self) -> int:
        return self.conn.execute("SELECT COUNT(DISTINCT property_id) FROM properties_view").fetchone()[0]

    # --- lists ---------------------------------------------------------------------------
    def rows(self, profile, *, sort="rank", direction="asc", group=None, status=None,
             county=None, max_drive=None, min_score=None, q=None, limit=MAX_ROWS) -> list[dict]:
        col = SORT_COLUMNS.get(sort, "rank")
        order = "DESC" if direction == "desc" else "ASC"
        where, args = ["profile = ?"], [profile]
        for column, value in (("workbench_group", group), ("status", status), ("county", county)):
            if value:
                where.append(f"{column} = ?")
                args.append(value)
        if max_drive is not None:
            where.append("drive_minutes IS NOT NULL AND drive_minutes <= ?")
            args.append(max_drive)
        if min_score is not None:
            where.append("score IS NOT NULL AND score >= ?")
            args.append(min_score)
        if q:
            where.append("instr(lower(name), ?) > 0")
            args.append(q.lower())
        sql = (f"SELECT {', '.join(LIST_COLUMNS)} FROM properties_view WHERE {' AND '.join(where)} "
               f"ORDER BY {col} IS NULL, {col} {order}, rank IS NULL, rank, property_id LIMIT ?")
        args.append(int(limit))
        return [_list_row(r) for r in self.conn.execute(sql, args)]

    def distinct(self, profile, column) -> list[str]:
        if column not in ("workbench_group", "status", "county"):
            raise ValueError(column)
        return [r[0] for r in self.conn.execute(
            f"SELECT DISTINCT {column} FROM properties_view WHERE profile = ? AND {column} IS NOT NULL "
            f"ORDER BY {column}", (profile,))]

    def row(self, property_id, profile) -> dict | None:
        r = self.conn.execute(
            f"SELECT {', '.join(LIST_COLUMNS)} FROM properties_view WHERE property_id = ? AND profile = ?",
            (property_id, profile)).fetchone()
        return _list_row(r) if r else None

    def compare(self, ids, profile) -> list[dict]:
        out = []
        for pid in ids[:MAX_COMPARE]:
            r = self.row(pid, profile)
            if r:
                out.append(r)
        return out

    # --- dossier -------------------------------------------------------------------------
    def dossier(self, property_id, profile):
        r = self.conn.execute("SELECT dossier_json FROM dossier_view WHERE property_id = ? AND profile = ?",
                              (property_id, profile)).fetchone()
        return _json(r[0], None) if r else None

    def notes(self, property_id) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT created_at, author, body FROM notes WHERE property_id = ? ORDER BY created_at DESC, id DESC",
            (property_id,))]

    def state(self, property_id) -> dict | None:
        r = self.conn.execute("SELECT decision, updated_at FROM states WHERE property_id = ?",
                              (property_id,)).fetchone()
        return dict(r) if r else None

    def research_tasks(self, property_id) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT title, status, updated_at FROM research_tasks WHERE property_id = ? ORDER BY id",
            (property_id,))]

    def listing_history(self, property_id) -> list[dict]:
        rows = []
        for r in self.conn.execute(
                "SELECT observed_at, status, price, url FROM listing_history WHERE property_id = ? "
                "ORDER BY observed_at DESC, id DESC", (property_id,)):
            d = dict(r)
            d["safe_url"] = safe_link(d.get("url"))
            rows.append(d)
        return rows

    def map_points(self, profile) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT property_id, lat, lng, label, score_band FROM map_points WHERE profile = ? "
            "AND lat IS NOT NULL AND lng IS NOT NULL ORDER BY label, property_id", (profile,))]


def open_snapshot() -> Snapshot:
    """Open the current snapshot or raise SnapshotMissing / SnapshotUnsupported."""
    path = snapshot_path()
    if not path or not os.path.isfile(path):
        raise SnapshotMissing()
    try:
        conn = connect(path)
    except sqlite3.Error as err:
        log.warning("land snapshot could not be opened: %s", err)
        raise SnapshotUnsupported("unreadable") from err
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        missing = [t for t in REQUIRED_TABLES if t not in tables]
        if missing:
            raise SnapshotUnsupported(f"missing tables {missing}")
        meta = _read_meta(conn)
        version = str(meta.get("schema_version") or "")
        if version not in KNOWN_SCHEMA_VERSIONS:
            raise SnapshotUnsupported(f"schema_version {version[:20]!r} is not supported")
    except SnapshotUnsupported as err:
        conn.close()
        log.warning("land snapshot not supported: %s", err)
        raise
    except sqlite3.Error as err:
        conn.close()
        log.warning("land snapshot not supported: %s", err)
        raise SnapshotUnsupported("not a usable snapshot") from err
    return Snapshot(conn, meta)


def snapshot_summary() -> dict | None:
    """Counts and freshness for the home card, or None when there is no usable snapshot."""
    try:
        with open_snapshot() as snap:
            return {"properties": snap.property_count(), "generated_at_pt": snap.generated_at_pt,
                    "cli_short_sha": snap.cli_short_sha}
    except (SnapshotMissing, SnapshotUnsupported):
        return None


# --- helpers -------------------------------------------------------------------------------
def format_pt(value) -> str:
    """ISO 8601 time (UTC when no zone) -> '2026-10-20 9:41 AM PT'. Unparseable -> 'unknown'."""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return "unknown"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    local = dt.astimezone(PT)
    return f"{local:%Y-%m-%d} {local.hour % 12 or 12}:{local:%M} {'AM' if local.hour < 12 else 'PM'} PT"


def safe_link(url) -> str | None:
    """Return ``url`` only when it is an absolute http or https URL with a host, else None."""
    if not isinstance(url, str):
        return None
    url = url.strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme.lower() in ("http", "https") and parts.netloc and not any(c in url for c in "\r\n\t "):
        return url
    return None


def _json(raw, default):
    try:
        return loads_finite(raw) if raw else default
    except (TypeError, ValueError):
        return default


def _list_row(r) -> dict:
    d = dict(r)
    reasons = _json(d.pop("reasons_json"), [])
    d["reasons"] = [str(x) for x in reasons] if isinstance(reasons, list) else []
    links = _json(d.pop("listing_links_json"), [])
    d["links"] = []
    for item in links if isinstance(links, list) else []:
        if isinstance(item, dict):
            label, url = str(item.get("label") or "Listing"), item.get("url")
        else:
            label, url = "Listing", item
        d["links"].append({"label": label, "url": safe_link(url), "raw": "" if url is None else str(url)})
    return d

