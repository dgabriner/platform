"""Land's platform snapshot contract, version 1.

``platform-snapshot.schema-v1.json`` next to this file is a verbatim copy of Land's
docs/contracts/platform-snapshot.schema-v1.json (CLI main c25e67a). The schema describes the
snapshot as one JSON document; the SQLite file stores each array as a table of the same name
with the same columns, and ``meta`` as a single row whose ``profile_ids`` and ``row_counts``
columns, like ``map_layers.geojson``, hold JSON text.

``contract_errors`` streams every row of an open snapshot through the schema (the keywords the
contract uses, the same subset Land's own checker covers), then adds the rules the schema states
in prose: plain text (no HTML tags), coordinates rounded to 4 decimal places, a point bbox equal
to its point, row counts and profile ids that match, and map keys that name a property. The
page code reads the same tables; only the import runs the full check.
"""
import math
import re
from functools import lru_cache
from pathlib import Path

from platform_app.core.numbers import loads_finite

SCHEMA_FILE = Path(__file__).with_name("platform-snapshot.schema-v1.json")
SCHEMA_VERSION = 1

# Table -> columns, in the contract's order.
TABLE_COLUMNS = {
    "meta": ("schema_version", "generated_at", "source_sha", "profile_ids", "row_counts"),
    "profiles": ("id", "slug", "name", "origin_label", "origin_lat", "origin_lng"),
    "properties": ("parcel_key", "display_address", "county", "acres", "listing_status", "price", "lat", "lon",
                   "bbox_west", "bbox_south", "bbox_east", "bbox_north"),
    "property_profiles": ("parcel_key", "profile_id", "group_key", "group_label", "score", "rank",
                          "drive_minutes", "drive_method"),
    "listing_links": ("parcel_key", "position", "label", "url"),
    "dossier_items": ("parcel_key", "profile_id", "section", "position", "text", "source_label", "source_url"),
    "comparison_sets": ("set_id", "profile_id", "name"),
    "comparison_members": ("set_id", "profile_id", "position", "parcel_key"),
    "comparison_cells": ("set_id", "profile_id", "row_position", "column_position", "row_id", "row_label",
                         "row_group", "higher_is_better", "text", "numeric_value", "is_best"),
    "map_layers": ("profile_id", "geojson"),
}
DATA_TABLES = tuple(t for t in TABLE_COLUMNS if t != "meta")  # the row_counts keys
JSON_COLUMNS = {"meta": ("profile_ids", "row_counts"), "map_layers": ("geojson",)}
# Tables whose parcel_key column is an opaque property key.
KEY_TABLES = ("properties", "property_profiles", "listing_links", "dossier_items", "comparison_members")
SECTIONS = ("snapshot", "why", "concerns", "dimensions", "evidence", "sources", "research", "county", "notes",
            "checklist", "decision", "attribution")
GROUP_KEYS = ("ranked", "below_county_bar", "excluded", "under_contract", "auction", "rejected")
# Text the pages show. Land writes it as plain text; the import refuses anything with a tag.
PLAIN_TEXT = {
    "profiles": ("slug", "name", "origin_label"),
    "properties": ("display_address", "county", "listing_status"),
    "property_profiles": ("group_label",),
    "listing_links": ("label",),
    "dossier_items": ("text", "source_label"),
    "comparison_sets": ("name",),
    "comparison_cells": ("row_label", "row_group", "text"),
}
HTML_TAG = re.compile(r"</?[a-z][^>]*>", re.IGNORECASE)  # Land's snapshotHasHtml
COORD_DIGITS = 4
POINT_COLUMNS = ("lat", "lon", "bbox_west", "bbox_south", "bbox_east", "bbox_north")


@lru_cache(maxsize=1)
def load_schema() -> dict:
    return loads_finite(SCHEMA_FILE.read_text(encoding="utf-8"))


# --- the JSON Schema subset the contract uses ------------------------------------------------
def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _matches_type(v, t) -> bool:
    if t == "object":
        return isinstance(v, dict)
    if t == "array":
        return isinstance(v, list)
    if t == "string":
        return isinstance(v, str)
    if t == "number":
        return _is_number(v)
    if t == "integer":
        return _is_number(v) and float(v).is_integer()  # finite-ok: _is_number checked it is finite
    if t == "boolean":
        return isinstance(v, bool)
    if t == "null":
        return v is None
    return False


def _same(a, b) -> bool:
    """JSON equality: true is not 1, and 1 equals 1.0 (JSON has one number type)."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if _is_number(a) and _is_number(b):
        return a == b
    return type(a) is type(b) and a == b


@lru_cache(maxsize=64)
def _pattern(p):
    # JSON Schema patterns are ECMAScript: '$' is the very end, and \d, \S are ASCII classes.
    if p.endswith("$") and not p.endswith("\\$"):
        p = p[:-1] + r"\Z"
    return re.compile(p, re.ASCII)


def _length(s) -> int:
    return len(s.encode("utf-16-le")) // 2  # JSON Schema counts what JavaScript counts


def schema_errors(value, schema, at="$") -> list[str]:
    errors = []
    if "const" in schema and not _same(value, schema["const"]):
        return [f"{at} must be {schema['const']!r}"]
    if "enum" in schema and not any(_same(value, x) for x in schema["enum"]):
        return [f"{at} is not an allowed value"]
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_matches_type(value, t) for t in types):
            return [f"{at} has the wrong type"]
    if isinstance(value, str):
        if "minLength" in schema and _length(value) < schema["minLength"]:
            errors.append(f"{at} is too short")
        if "maxLength" in schema and _length(value) > schema["maxLength"]:
            errors.append(f"{at} is too long")
        if "pattern" in schema and not _pattern(schema["pattern"]).search(value):
            errors.append(f"{at} does not match the pattern")
    if _is_number(value):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{at} is below the minimum")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{at} is above the maximum")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{at} has too few items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{at} has too many items")
        if "items" in schema:
            for i, item in enumerate(value):
                errors.extend(schema_errors(item, schema["items"], f"{at}[{i}]"))
    if isinstance(value, dict) and "properties" in schema:
        props = schema["properties"]
        errors.extend(f"{at}.{k} is required" for k in schema.get("required", ()) if k not in value)
        if schema.get("additionalProperties") is False:
            errors.extend(f"{at}.{k} is not allowed" for k in value if k not in props)
        for k, child in props.items():
            if k in value:
                errors.extend(schema_errors(value[k], child, f"{at}.{k}"))
    return errors


# --- reading rows as document items ------------------------------------------------------------
class ContractError(ValueError):
    pass


def _decode(table, row: dict) -> dict:
    for col in JSON_COLUMNS.get(table, ()):
        raw = row.get(col)
        try:
            row[col] = loads_finite(raw) if isinstance(raw, str) else raw
        except ValueError:
            raise ContractError(f"{table}.{col} is not JSON") from None
    return row


def table_rows(conn, table):
    """Yield each row of ``table`` as the dict the schema describes (JSON columns decoded)."""
    cols = TABLE_COLUMNS[table]
    cur = conn.execute(f"SELECT {', '.join(cols)} FROM {table}")
    for values in cur:
        yield _decode(table, dict(zip(cols, values)))


def read_meta(conn) -> dict:
    """The single meta row, decoded. Raises ContractError when there is not exactly one."""
    rows = list(table_rows(conn, "meta"))
    if len(rows) != 1:
        raise ContractError(f"meta must hold exactly one row, found {len(rows)}")
    return rows[0]


def _rounded(v) -> bool:
    return v is None or (_is_number(v) and round(v, COORD_DIGITS) == v)


def contract_errors(conn, limit=8, *, key_ok=None) -> list[str]:
    """Every way the open snapshot breaks the contract, up to ``limit`` messages. ``key_ok`` is an
    extra test for parcel keys (the import passes the page route's)."""
    schema = load_schema()
    errors = []

    def add(msgs):
        errors.extend(msgs)
        return len(errors) >= limit

    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    missing = [t for t in TABLE_COLUMNS if t not in tables]
    if missing:
        return [f"missing tables: {', '.join(missing)}"]
    for table, cols in TABLE_COLUMNS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        lacking = [c for c in cols if c not in have]
        if lacking and add([f"{table} lacks columns: {', '.join(lacking)}"]):
            return errors[:limit]
    if errors:
        return errors[:limit]
    try:
        meta = read_meta(conn)
    except ContractError as err:
        return [str(err)]
    if add(schema_errors(meta, schema["properties"]["meta"], "$.meta")):
        return errors[:limit]
    keys = set()
    try:
        for table in DATA_TABLES:
            item_schema = schema["properties"][table]["items"]
            for i, row in enumerate(table_rows(conn, table)):
                at = f"$.{table}[{i}]"
                found = schema_errors(row, item_schema, at)
                for col in PLAIN_TEXT.get(table, ()):
                    if isinstance(row.get(col), str) and HTML_TAG.search(row[col]):
                        found.append(f"{at}.{col} has HTML; snapshot text is plain text")
                if table == "properties":
                    keys.add(row["parcel_key"])
                    if not all(_rounded(row[c]) for c in POINT_COLUMNS):
                        found.append(f"{at} coordinates are not rounded to {COORD_DIGITS} decimal places")
                    if row["lat"] is not None and (row["bbox_south"], row["bbox_north"], row["bbox_west"],
                                                   row["bbox_east"]) != (row["lat"], row["lat"], row["lon"],
                                                                         row["lon"]):
                        found.append(f"{at} bbox is not the point")
                if table == "map_layers" and not found:
                    for j, feature in enumerate(row["geojson"]["features"]):
                        coords = feature["geometry"]["coordinates"]
                        if not all(_rounded(c) for c in coords):
                            found.append(f"{at}.geojson.features[{j}] coordinates are not rounded to "
                                         f"{COORD_DIGITS} decimal places")
                        if feature["properties"]["parcel_key"] not in keys:
                            found.append(f"{at}.geojson.features[{j}] names a parcel_key that is not a property")
                if key_ok and isinstance(row.get("parcel_key"), str) and not key_ok(row["parcel_key"]):
                    found.append(f"{at}.parcel_key cannot be reached by the page route")
                if found and add(found):
                    return errors[:limit]
    except ContractError as err:
        return (errors + [str(err)])[:limit]
    if not errors:
        counts = meta["row_counts"]
        for table in DATA_TABLES:
            actual = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if counts.get(table) != actual:
                errors.append(f"meta row_counts.{table} is {counts.get(table)!r} but the table has {actual} rows")
        profile_ids = {r[0] for r in conn.execute("SELECT id FROM profiles")}
        if sorted(set(meta["profile_ids"])) != sorted(profile_ids) or len(meta["profile_ids"]) != len(profile_ids):
            errors.append("meta profile_ids does not list each profile once")
    return errors[:limit]
