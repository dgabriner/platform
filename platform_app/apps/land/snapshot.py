"""Read only access to the Land Intelligence snapshot (docs/specs/land-view.md).

The snapshot is a SQLite file the box exports under Land's platform snapshot contract v1
(contract.py, platform-snapshot.schema-v1.json). This module opens it with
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

from platform_app.apps.land import contract
from platform_app.core.numbers import finite, loads_finite

log = logging.getLogger(__name__)

KNOWN_SCHEMA_VERSIONS = (contract.SCHEMA_VERSION,)
DEFAULT_PATH = "~/platform-data/land/current.sqlite"
PT = ZoneInfo("America/Los_Angeles")
REQUIRED_TABLES = tuple(contract.TABLE_COLUMNS)

# Query arg -> exported column. Only these names ever reach SQL as identifiers.
SORT_COLUMNS = {
    "rank": "pp.rank", "score": "pp.score", "drive": "pp.drive_minutes", "price": "p.price",
    "acres": "p.acres", "name": "p.display_address", "county": "p.county", "status": "p.listing_status",
}
FILTER_COLUMNS = {"group": "pp.group_key", "status": "p.listing_status", "county": "p.county"}
ROW_SQL = ("SELECT p.parcel_key, p.display_address, p.county, p.acres, p.listing_status, p.price, p.lat, p.lon, "
           "pp.group_key, pp.group_label, pp.score, pp.rank, pp.drive_minutes, pp.drive_method "
           "FROM property_profiles pp JOIN properties p ON p.parcel_key = pp.parcel_key")
GROUP_TITLES = {"ranked": "Ranked", "below_county_bar": "Below county bar", "excluded": "Excluded",
                "under_contract": "Under contract", "auction": "Auction", "rejected": "Rejected"}
SECTION_TITLES = {"snapshot": "Snapshot", "why": "Why it fits", "concerns": "Concerns", "dimensions": "Dimensions",
                  "evidence": "Evidence", "sources": "Sources", "research": "Research", "county": "County",
                  "notes": "Notes", "checklist": "Site visit checklist", "decision": "Decision",
                  "attribution": "Attribution"}
MAX_ROWS = 500
MAX_COMPARE = 6
MAX_KEY_LENGTH = 120  # parcel_key maxLength in the contract; keys are opaque and never parsed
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
    def source_short_sha(self) -> str:
        sha = self.meta.get("source_sha")
        return sha[:7] if isinstance(sha, str) and sha else "unknown"

    def profiles(self) -> list[dict]:
        """Profiles in meta.profile_ids order, then any others by id."""
        raw = self.meta.get("profile_ids") if isinstance(self.meta.get("profile_ids"), list) else []
        order = [pid for pid in raw if isinstance(pid, str)]  # skip non-text entries (no 500)
        rows = [dict(r) for r in self.conn.execute("SELECT id, slug, name FROM profiles ORDER BY id")]
        rank = {pid: i for i, pid in enumerate(order)}
        return sorted(rows, key=lambda r: (rank.get(r["id"], len(rank)), r["id"]))

    def pick_profile(self, wanted: str | None) -> str | None:
        ids = [p["id"] for p in self.profiles()]
        if wanted in ids:
            return wanted
        return ids[0] if ids else None

    def property_count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM properties").fetchone()[0]

    # --- lists ---------------------------------------------------------------------------
    def rows(self, profile, *, sort="rank", direction="asc", group=None, status=None,
             county=None, max_drive=None, min_score=None, q=None, limit=MAX_ROWS) -> list[dict]:
        col = SORT_COLUMNS.get(sort, "pp.rank")
        order = "DESC" if direction == "desc" else "ASC"
        where, args = ["pp.profile_id = ?"], [profile]
        for name, value in (("group", group), ("status", status), ("county", county)):
            if value:
                where.append(f"{FILTER_COLUMNS[name]} = ?")
                args.append(value)
        if max_drive is not None:
            where.append("pp.drive_minutes IS NOT NULL AND pp.drive_minutes <= ?")
            args.append(max_drive)
        if min_score is not None:
            where.append("pp.score IS NOT NULL AND pp.score >= ?")
            args.append(min_score)
        if q:
            where.append("instr(lower(p.display_address), ?) > 0")
            args.append(q.lower())
        sql = (f"{ROW_SQL} WHERE {' AND '.join(where)} "
               f"ORDER BY {col} IS NULL, {col} {order}, pp.rank IS NULL, pp.rank, pp.score IS NULL, "
               f"pp.score DESC, p.parcel_key LIMIT ?")
        args.append(int(limit))
        return self._with_links([_row(r) for r in self.conn.execute(sql, args)])

    def top(self, profile, limit=10) -> list[dict]:
        """Ranked rows by rank (the CLI's own order)."""
        sql = f"{ROW_SQL} WHERE pp.profile_id = ? AND pp.group_key = 'ranked' ORDER BY pp.rank IS NULL, pp.rank, " \
              "p.parcel_key LIMIT ?"
        return self._with_links([_row(r) for r in self.conn.execute(sql, (profile, int(limit)))])

    def distinct(self, profile, name) -> list[str]:
        column = FILTER_COLUMNS[name]
        values = [r[0] for r in self.conn.execute(
            f"SELECT DISTINCT {column} FROM property_profiles pp JOIN properties p ON p.parcel_key = pp.parcel_key "
            f"WHERE pp.profile_id = ? AND {column} IS NOT NULL ORDER BY {column}", (profile,))]
        if name == "group":
            values.sort(key=lambda g: contract.GROUP_KEYS.index(g) if g in contract.GROUP_KEYS else 99)
        return values

    def row(self, parcel_key, profile) -> dict | None:
        r = self.conn.execute(f"{ROW_SQL} WHERE pp.parcel_key = ? AND pp.profile_id = ?",
                              (parcel_key, profile)).fetchone()
        return self._with_links([_row(r)])[0] if r else None

    def compare(self, keys, profile) -> list[dict]:
        out = []
        for key in keys[:MAX_COMPARE]:
            r = self.row(key, profile)
            if r:
                out.append(r)
        return out

    def links(self, parcel_key) -> list[dict]:
        return [{"label": r["label"], "url": safe_link(r["url"]), "raw": r["url"] or ""}
                for r in self.conn.execute("SELECT label, url FROM listing_links WHERE parcel_key = ? "
                                           "ORDER BY position", (parcel_key,))]

    def _with_links(self, rows):
        for r in rows:
            r["links"] = self.links(r["parcel_key"])
        return rows

    # --- dossier -------------------------------------------------------------------------
    def dossier(self, parcel_key, profile) -> list[dict]:
        """Sections in the contract's order, each a list of plain text items."""
        by_section = {}
        for r in self.conn.execute(
                "SELECT section, text, source_label, source_url FROM dossier_items "
                "WHERE parcel_key = ? AND profile_id = ? ORDER BY position", (parcel_key, profile)):
            by_section.setdefault(r["section"], []).append(
                {"text": r["text"], "source_label": r["source_label"], "source_url": safe_link(r["source_url"]),
                 "raw_url": r["source_url"] or ""})
        known = [s for s in contract.SECTIONS if s in by_section]
        extra = sorted(s for s in by_section if s not in contract.SECTIONS)
        return [{"section": s, "title": SECTION_TITLES.get(s, str(s)), "items": by_section[s]}
                for s in known + extra]

    # --- comparison sets -----------------------------------------------------------------
    def comparison_sets(self, profile) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT set_id, name FROM comparison_sets WHERE profile_id = ? ORDER BY name, set_id", (profile,))]

    def comparison(self, set_id, profile) -> dict | None:
        head = self.conn.execute("SELECT set_id, name FROM comparison_sets WHERE set_id = ? AND profile_id = ?",
                                 (set_id, profile)).fetchone()
        if head is None:
            return None
        members = []
        for r in self.conn.execute(
                "SELECT m.position, m.parcel_key, p.display_address FROM comparison_members m "
                "LEFT JOIN properties p ON p.parcel_key = m.parcel_key WHERE m.set_id = ? AND m.profile_id = ? "
                "ORDER BY m.position", (set_id, profile)):
            members.append(dict(r))
        rows = {}
        for c in self.conn.execute(
                "SELECT row_position, column_position, row_id, row_label, row_group, text, is_best "
                "FROM comparison_cells WHERE set_id = ? AND profile_id = ? ORDER BY row_position, column_position",
                (set_id, profile)):
            row = rows.setdefault(c["row_position"], {"label": c["row_label"], "group": c["row_group"],
                                                      "row_id": c["row_id"], "cells": {}})
            row["cells"][c["column_position"]] = {"text": c["text"], "best": c["is_best"] == 1}
        columns = [m["position"] for m in members]
        table = [{**row, "cells": [row["cells"].get(col) for col in columns]} for _pos, row in sorted(rows.items())]
        return {"set_id": head["set_id"], "name": head["name"], "members": members, "rows": table}

    # --- map -----------------------------------------------------------------------------
    def map_features(self, profile) -> list[dict]:
        """The profile's map layer as rows: key, address, lat, lon, score, group, visible."""
        r = self.conn.execute("SELECT geojson FROM map_layers WHERE profile_id = ?", (profile,)).fetchone()
        layer = _json(r[0], None) if r else None
        features = layer.get("features") if isinstance(layer, dict) else None
        names = {k: a for k, a in self.conn.execute("SELECT parcel_key, display_address FROM properties")}
        out = []
        for f in features if isinstance(features, list) else []:
            try:
                geom, props = f["geometry"], f["properties"]
                if geom.get("type") != "Point":
                    continue
                lon, lat = finite(geom["coordinates"][0]), finite(geom["coordinates"][1])
                key = props["parcel_key"]
            except (KeyError, IndexError, TypeError, AttributeError):
                continue
            if lat is None or lon is None or not isinstance(key, str):
                continue
            out.append({"parcel_key": key, "name": names.get(key) or key, "lat": lat, "lon": lon,
                        "score": finite(props.get("score")), "group_key": props.get("group_key"),
                        "visible": props.get("visible") is True})
        return sorted(out, key=lambda x: (not x["visible"], x["name"], x["parcel_key"]))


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
        try:
            meta = contract.read_meta(conn)
        except contract.ContractError as err:
            raise SnapshotUnsupported(str(err)) from None
        version = meta.get("schema_version")
        if isinstance(version, bool) or version not in KNOWN_SCHEMA_VERSIONS:
            raise SnapshotUnsupported(f"schema_version {str(version)[:20]!r} is not supported")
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
    """Counts and freshness for the home card, or None when there is no usable snapshot.
    Inside a request the result is kept in the request's WSGI environ (not ``g``, which lives as
    long as the app context and can span requests), so /home opens the snapshot once although
    home_visible and home_summary both ask."""
    from flask import has_request_context, request
    if has_request_context():
        key = "platform.land.snapshot_summary"
        if key not in request.environ:
            request.environ[key] = _read_summary()
        return request.environ[key]
    return _read_summary()


def _read_summary() -> dict | None:
    try:
        with open_snapshot() as snap:
            return {"properties": snap.property_count(), "generated_at_pt": snap.generated_at_pt,
                    "source_short_sha": snap.source_short_sha}
    except (SnapshotMissing, SnapshotUnsupported, sqlite3.Error):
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


def _row(r) -> dict:
    d = dict(r)
    for col in ("acres", "price", "lat", "lon", "score", "drive_minutes"):
        d[col] = finite(d.get(col)) if d.get(col) is not None else None
    d["group_title"] = GROUP_TITLES.get(d["group_key"], d["group_key"])
    return d
