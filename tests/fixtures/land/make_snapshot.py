"""Build a fake Land Intelligence platform snapshot (contract v1) for tests.

The tables, columns, CHECK rules and indexes are Land's (docs/contracts/platform-snapshot.schema-v1.json,
copied next to this file as schema-v1.json; DDL as Land's src/lib/platform/sqlite.ts writes it).
journal_mode DELETE, foreign keys on, tables and indexes only. Every value is clearly fake: made up
names, example.test hosts, no real parcels. Two profiles, three properties, one comparison set
per profile, one map layer per profile with points at 4 decimal places.

Land's own 991 KB fixture is not committed here (binary size gate); a test reads it only when
LAND_CONTRACT_FIXTURE points at it.

    python tests/fixtures/land/make_snapshot.py /tmp/land.sqlite   # writes a file by hand
"""
import json
import sqlite3
import sys

DDL = """
CREATE TABLE meta (
  schema_version INTEGER PRIMARY KEY CHECK (schema_version = 1),
  generated_at TEXT NOT NULL,
  source_sha TEXT NOT NULL,
  profile_ids TEXT NOT NULL,
  row_counts TEXT NOT NULL
);
CREATE TABLE profiles (
  id TEXT PRIMARY KEY,
  slug TEXT NOT NULL,
  name TEXT NOT NULL,
  origin_label TEXT NOT NULL,
  origin_lat REAL NOT NULL,
  origin_lng REAL NOT NULL
);
CREATE TABLE properties (
  parcel_key TEXT PRIMARY KEY,
  display_address TEXT NOT NULL,
  county TEXT,
  acres REAL CHECK (acres IS NULL OR acres >= 0),
  listing_status TEXT,
  price INTEGER CHECK (price IS NULL OR price >= 0),
  lat REAL,
  lon REAL,
  bbox_west REAL,
  bbox_south REAL,
  bbox_east REAL,
  bbox_north REAL,
  CHECK (
    (lat IS NULL AND lon IS NULL AND bbox_west IS NULL AND bbox_south IS NULL AND bbox_east IS NULL AND bbox_north IS NULL)
    OR (lat IS NOT NULL AND lon IS NOT NULL AND lat >= -90 AND lat <= 90 AND lon >= -180 AND lon <= 180
        AND bbox_west = lon AND bbox_east = lon AND bbox_south = lat AND bbox_north = lat)
  )
);
CREATE TABLE property_profiles (
  profile_id TEXT NOT NULL REFERENCES profiles(id),
  parcel_key TEXT NOT NULL REFERENCES properties(parcel_key),
  group_key TEXT NOT NULL CHECK (group_key IN ('ranked', 'below_county_bar', 'excluded', 'under_contract', 'auction', 'rejected')),
  group_label TEXT NOT NULL,
  score REAL,
  rank INTEGER CHECK (rank IS NULL OR rank >= 1),
  drive_minutes REAL CHECK (drive_minutes IS NULL OR drive_minutes >= 0),
  drive_method TEXT CHECK (drive_method IS NULL OR drive_method IN ('measured', 'routed', 'estimated')),
  PRIMARY KEY (profile_id, parcel_key)
);
CREATE TABLE listing_links (
  parcel_key TEXT NOT NULL REFERENCES properties(parcel_key),
  position INTEGER NOT NULL CHECK (position >= 0),
  label TEXT NOT NULL,
  url TEXT NOT NULL CHECK (url LIKE 'https://%' OR url LIKE 'http://%'),
  PRIMARY KEY (parcel_key, position)
);
CREATE TABLE dossier_items (
  parcel_key TEXT NOT NULL REFERENCES properties(parcel_key),
  profile_id TEXT NOT NULL REFERENCES profiles(id),
  section TEXT NOT NULL CHECK (section IN ('snapshot', 'why', 'concerns', 'dimensions', 'evidence', 'sources', 'research', 'county', 'notes', 'checklist', 'decision', 'attribution')),
  position INTEGER NOT NULL CHECK (position >= 0),
  text TEXT NOT NULL,
  source_label TEXT,
  source_url TEXT CHECK (source_url IS NULL OR source_url LIKE 'https://%' OR source_url LIKE 'http://%'),
  PRIMARY KEY (parcel_key, profile_id, section, position)
);
CREATE TABLE comparison_sets (
  set_id TEXT NOT NULL,
  profile_id TEXT NOT NULL REFERENCES profiles(id),
  name TEXT NOT NULL,
  PRIMARY KEY (set_id, profile_id)
);
CREATE TABLE comparison_members (
  set_id TEXT NOT NULL,
  profile_id TEXT NOT NULL,
  position INTEGER NOT NULL CHECK (position >= 0),
  parcel_key TEXT NOT NULL REFERENCES properties(parcel_key),
  PRIMARY KEY (set_id, profile_id, position),
  FOREIGN KEY (set_id, profile_id) REFERENCES comparison_sets(set_id, profile_id)
);
CREATE TABLE comparison_cells (
  set_id TEXT NOT NULL,
  profile_id TEXT NOT NULL,
  row_position INTEGER NOT NULL CHECK (row_position >= 0),
  column_position INTEGER NOT NULL CHECK (column_position >= 0),
  row_id TEXT NOT NULL,
  row_label TEXT NOT NULL,
  row_group TEXT,
  higher_is_better INTEGER CHECK (higher_is_better IS NULL OR higher_is_better IN (0, 1)),
  text TEXT NOT NULL,
  numeric_value REAL,
  is_best INTEGER NOT NULL CHECK (is_best IN (0, 1)),
  PRIMARY KEY (set_id, profile_id, row_position, column_position),
  FOREIGN KEY (set_id, profile_id) REFERENCES comparison_sets(set_id, profile_id)
);
CREATE TABLE map_layers (
  profile_id TEXT PRIMARY KEY REFERENCES profiles(id),
  geojson TEXT NOT NULL
);
CREATE INDEX property_profiles_group_idx ON property_profiles(profile_id, group_key);
CREATE INDEX listing_links_parcel_idx ON listing_links(parcel_key);
CREATE INDEX dossier_items_section_idx ON dossier_items(parcel_key, profile_id, section);
CREATE INDEX comparison_members_set_idx ON comparison_members(set_id, profile_id);
CREATE INDEX comparison_cells_set_idx ON comparison_cells(set_id, profile_id);
CREATE INDEX properties_county_idx ON properties(county);
"""
DATA_TABLES = ("profiles", "properties", "property_profiles", "listing_links", "dossier_items",
               "comparison_sets", "comparison_members", "comparison_cells", "map_layers")

PROFILES = [
    ("danny-default", "danny-default", "Danny Default (fake)", "Example City, CA", 37.7749, -122.4194),
    ("quiet-retreat", "quiet-retreat", "Quiet Retreat (fake)", "Example City, CA", 37.7749, -122.4194),
]
# parcel_key, display_address, county, acres, listing_status, price, lat, lon
PROPS = [
    ("ex-oak", "Example Oak Flat (fake)", "Example", 22.0, "active", 410000, 38.5123, -122.2101),
    ("ex-creek", "Example Creek Bend (fake)", "Sample", 11.5, "pending", 289000, 39.1207, -121.6142),
    ("ex-ridge", "Example Ridge View (fake)", "Example", 6.0, "active", 199000, 38.9105, -120.8133),
]
LINKS = [
    ("ex-oak", 0, "Example listing", "https://listings.example.test/oak"),
    ("ex-ridge", 0, "Example listing", "http://listings.example.test/ridge"),
]
# profile -> key -> (group_key, group_label, score, rank, drive_minutes, drive_method)
SCORES = {
    "danny-default": {"ex-oak": ("ranked", "Ranked", 82.5, 1, 95.0, "measured"),
                      "ex-creek": ("ranked", "Ranked", 71.0, 2, 140.0, "routed"),
                      "ex-ridge": ("below_county_bar", "Below county bar", 55.0, None, 180.0, "estimated")},
    "quiet-retreat": {"ex-ridge": ("ranked", "Ranked", 88.0, 1, 180.0, "estimated"),
                      "ex-creek": ("ranked", "Ranked", 64.0, 2, 140.0, "routed"),
                      "ex-oak": ("excluded", "Excluded: drive over max, 95 min, measured", None, None, 95.0,
                                 "measured")},
}
META = {
    "schema_version": 1,
    "generated_at": "2026-10-20T16:41:00.000Z",
    "source_sha": "0123456789abcdef0123456789abcdef01234567",
}


def _dossier(key, name, profile):
    yield ("snapshot", 0, f"Fake dossier for {name}", None, None)
    yield ("why", 0, f"Example reason for {profile} (fake)", None, None)
    yield ("concerns", 0, "Example concern: access road is seasonal (fake)", None, None)
    yield ("research", 0, "Example task: call the county (fake)", "Example County planning (fake)",
           "https://county.example.test/planning")
    yield ("research", 1, "Example gap: well log not found (fake)", None, None)
    yield ("attribution", 0, "Screening only. Example data (fake).", None, None)


def build(path, *, schema_version=1, meta_overrides=None, rename=None, profile_order=None) -> str:
    """Write the fake snapshot to ``path`` and return it. ``rename`` changes display addresses
    (used to prove a swapped file is picked up). ``profile_order`` sets meta.profile_ids (default:
    danny-default first, as Land writes it). A schema_version other than 1 is written with
    CHECK rules off, to test refusal."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode = DELETE")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(DDL)
    rename = rename or {}
    conn.executemany("INSERT INTO profiles VALUES (?,?,?,?,?,?)", PROFILES)
    for key, name, county, acres, status, price, lat, lon in PROPS:
        conn.execute("INSERT INTO properties VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (key, rename.get(key, name), county, acres, status, price, lat, lon, lon, lat, lon, lat))
    conn.executemany("INSERT INTO listing_links VALUES (?,?,?,?)", LINKS)
    for profile, _slug, *_rest in PROFILES:
        features = []
        for key, name, *_x, lat, lon in PROPS:
            group, label, score, rank, drive, method = SCORES[profile][key]
            conn.execute("INSERT INTO property_profiles (profile_id, parcel_key, group_key, group_label, score, "
                         "rank, drive_minutes, drive_method) VALUES (?,?,?,?,?,?,?,?)",
                         (profile, key, group, label, score, rank, drive, method))
            for section, pos, text, src_label, src_url in _dossier(key, rename.get(key, name), profile):
                conn.execute("INSERT INTO dossier_items VALUES (?,?,?,?,?,?,?)",
                             (key, profile, section, pos, text, src_label, src_url))
            features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                             "properties": {"parcel_key": key, "score": score, "group_key": group,
                                            "visible": group != "excluded"}})
        conn.execute("INSERT INTO map_layers VALUES (?, ?)",
                     (profile, json.dumps({"type": "FeatureCollection", "features": features},
                                          separators=(",", ":"))))
        conn.execute("INSERT INTO comparison_sets VALUES (?,?,?)", ("oak-vs-creek", profile, "Oak versus Creek (fake)"))
        conn.executemany("INSERT INTO comparison_members VALUES (?,?,?,?)",
                         [("oak-vs-creek", profile, 0, "ex-oak"), ("oak-vs-creek", profile, 1, "ex-creek")])
        cells = [
            (0, "asking", "Asking", None, None, ("$410,000", "$289,000"), (None, None), (0, 0)),
            (1, "drive", "Drive from Example City", None, 0, ("1h 35m", "2h 20m"), (95.0, 140.0), (1, 0)),
            (2, "county", "County", None, None, ("Example", "Sample"), (None, None), (0, 0)),
            (3, "water", "Water Confidence", "Dimensions", 1, ("62 · Example water note (fake)", "80 · Fake"),
             (62.0, 80.0), (0, 1)),
        ]
        for row_pos, row_id, row_label, row_group, hib, texts, nums, best in cells:
            for col in (0, 1):
                conn.execute("INSERT INTO comparison_cells VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                             ("oak-vs-creek", profile, row_pos, col, row_id, row_label, row_group, hib,
                              texts[col], nums[col], best[col]))
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in DATA_TABLES}
    meta = dict(META, schema_version=schema_version, profile_ids=json.dumps(list(profile_order or [p[0] for p in PROFILES])),
                row_counts=json.dumps(counts, separators=(",", ":")))
    meta.update(meta_overrides or {})
    if meta["schema_version"] != 1:
        conn.execute("PRAGMA ignore_check_constraints = ON")
    conn.execute("INSERT INTO meta (schema_version, generated_at, source_sha, profile_ids, row_counts) "
                 "VALUES (?,?,?,?,?)", (meta["schema_version"], meta["generated_at"], meta["source_sha"],
                                        meta["profile_ids"], meta["row_counts"]))
    conn.commit()
    conn.close()
    return str(path)


if __name__ == "__main__":
    print(build(sys.argv[1]))
