"""Ashtanga content: name folding for search, seed validation and the idempotent loader.

The draft reference content ships in `data/ashtanga_seed_v1.json` (series, sections, poses,
assets, ordered positions) with its illustrations under `assets/svg/`. `load_seed()` writes it
into the `ash_` tables:

* Insert only by default: a row whose natural key already exists is left alone, so running it
  twice adds nothing and a person's correction in the admin is never overwritten.
* `refresh=True` also rewrites existing rows, but only rows still marked `draft`. A row someone
  moved to `in_review` or `reviewed` is counted as `kept` and not touched.
* The whole seed is validated before the first write (reference integrity, ordering, missing or
  altered illustrations, unsafe SVG), and a bad seed raises `SeedError` and writes nothing.

The loader never commits; the caller (CLI, owner button, seed, tests) owns the transaction.
Null source metadata means "not encoded in the workbook", never zero.
"""
import hashlib
import json
import os
import re
import unicodedata

from platform_app.apps.ashtanga.models import (
    BREATHS, REVIEW_STATUSES, SIDES, AshAsset, AshPose, AshPosition, AshSection, AshSeries,
)
from platform_app.core.extensions import db

APP_DIR = os.path.dirname(os.path.abspath(__file__))
SEED_PATH = os.path.join(APP_DIR, "data", "ashtanga_seed_v1.json")
ASSETS_DIR = os.path.join(APP_DIR, "assets")
SUPPORTED_SCHEMA = 1

SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
ASSET_KEY_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
# SVGs are served as images, but they still must not carry scripts, handlers or outside links.
_UNSAFE_SVG = re.compile(rb"<\s*(script|foreignobject|iframe|object|embed|image)\b|\bon[a-z]+\s*=|javascript:|"
                         rb"<!\s*(doctype|entity)|(?:xlink:)?href\s*=", re.IGNORECASE)


class SeedError(ValueError):
    """The seed file is not safe or consistent enough to load. Carries every problem found."""

    def __init__(self, problems):
        self.problems = list(problems)
        shown = "; ".join(self.problems[:8])
        more = f" (+{len(self.problems) - 8} more)" if len(self.problems) > 8 else ""
        super().__init__(f"{len(self.problems)} problem(s) in the Ashtanga seed: {shown}{more}")


# --- name folding and search keys -------------------------------------------------------
def fold(text) -> str:
    """Lower case ASCII words: diacritics removed (Pascimottānāsana -> pascimottanasana),
    punctuation turned into single spaces."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    ascii_only = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", ascii_only.lower()).strip()


def loosen(folded: str) -> str:
    """A forgiving form for transliteration variants: no "h" and no doubled letters, so
    paschimottanasana, pascimottanasana and paschimottanasanna meet. Used beside fold(), never
    instead of it."""
    return re.sub(r"(.)\1+", r"\1", folded.replace("h", ""))


def search_keys(sanskrit, english, extra="") -> tuple[str, str]:
    text = " ".join(part for part in (fold(sanskrit), fold(english), fold(extra)) if part)
    return text[:400], loosen(text)[:400]


# --- reading and validating the seed ----------------------------------------------------
def read_seed(path=SEED_PATH) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)  # finite-ok: the bundled, reviewed seed file, not user input


def file_sha256(path) -> str:
    """SHA-256 of the file with CRLF turned into LF, so a Windows checkout verifies as well."""
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read().replace(b"\r\n", b"\n")).hexdigest()


def _is_blank(value) -> bool:
    return not isinstance(value, str) or not value.strip()


def _positive_or_none(value) -> bool:
    return value is None or (isinstance(value, int) and not isinstance(value, bool) and value > 0)


def validate_seed(data, assets_dir=ASSETS_DIR) -> list[str]:
    """Every problem in the seed, as readable strings. An empty list means it is safe to load."""
    problems = []
    if not isinstance(data, dict):
        return ["seed is not a JSON object"]
    if data.get("schema_version") != SUPPORTED_SCHEMA:
        problems.append(f"schema_version {data.get('schema_version')!r} is not {SUPPORTED_SCHEMA}")
    for table in ("series", "sections", "poses", "assets", "positions"):
        if not isinstance(data.get(table), list):
            problems.append(f"{table} is missing or not a list")
    if problems:
        return problems

    def ids(table, key="id"):
        seen = set()
        for row in data[table]:
            value = row.get(key)
            if _is_blank(value):
                problems.append(f"{table}: a row has no {key}")
            elif value in seen:
                problems.append(f"{table}: duplicate {key} {value!r}")
            seen.add(value)
        return seen

    series_ids, section_ids = ids("series"), ids("sections")
    pose_ids, asset_ids = ids("poses"), ids("assets")
    ids("positions")  # duplicate or missing position ids are problems too

    for row in data["series"]:
        if not SLUG_RE.fullmatch(row.get("id") or ""):
            problems.append(f"series {row.get('id')!r}: id must be a lowercase slug")
        if _is_blank(row.get("name")):
            problems.append(f"series {row.get('id')!r}: name is empty")
    section_orders = set()
    for row in data["sections"]:
        sid = row.get("id") or ""
        series_part, _, slug = sid.partition(":")
        if row.get("series_id") not in series_ids:
            problems.append(f"section {sid!r}: unknown series {row.get('series_id')!r}")
        if series_part != row.get("series_id") or not SLUG_RE.fullmatch(slug):
            problems.append(f"section {sid!r}: id must be <series>:<slug>")
        key = (row.get("series_id"), row.get("sort_order"))
        if key in section_orders:
            problems.append(f"section {sid!r}: duplicate sort_order {row.get('sort_order')!r} in its series")
        section_orders.add(key)
    for row in data["assets"]:
        key, rel = row.get("id") or "", row.get("path") or ""
        if not ASSET_KEY_RE.fullmatch(key):
            problems.append(f"asset {key!r}: id must be a lowercase slug")
        if not rel.startswith("svg/") or not rel.endswith(".svg") or ".." in rel or "\\" in rel:
            problems.append(f"asset {key!r}: path {rel!r} must be svg/<name>.svg")
            continue
        full = os.path.join(assets_dir, rel)
        if not os.path.isfile(full):
            problems.append(f"asset {key!r}: file {rel} is missing")
            continue
        with open(full, "rb") as fh:
            raw = fh.read()
        if file_sha256(full) != row.get("sha256"):
            problems.append(f"asset {key!r}: {rel} does not match its sha256")
        if _UNSAFE_SVG.search(raw) or b"<svg" not in raw:
            problems.append(f"asset {key!r}: {rel} is not a plain, script free SVG")
    for row in data["poses"]:
        pid = row.get("id") or ""
        if not SLUG_RE.fullmatch(pid):
            problems.append(f"pose {pid!r}: id must be a lowercase slug")
        if _is_blank(row.get("sanskrit_name")) or _is_blank(row.get("english_name")):
            problems.append(f"pose {pid!r}: both names are required")
        if row.get("asset_id") not in asset_ids:
            problems.append(f"pose {pid!r}: unknown asset {row.get('asset_id')!r}")
    by_section = {}
    for row in data["positions"]:
        pos = row.get("id") or ""
        if row.get("section_id") not in section_ids:
            problems.append(f"position {pos!r}: unknown section {row.get('section_id')!r}")
        if row.get("pose_id") not in pose_ids:
            problems.append(f"position {pos!r}: unknown pose {row.get('pose_id')!r}")
        if _is_blank(row.get("english_label")):
            problems.append(f"position {pos!r}: english_label is empty")
        if row.get("breath") is not None and row.get("breath") not in BREATHS:
            problems.append(f"position {pos!r}: breath {row.get('breath')!r} is not one of {BREATHS}")
        if row.get("side") is not None and row.get("side") not in SIDES:
            problems.append(f"position {pos!r}: side {row.get('side')!r} is not one of {SIDES}")
        for field in ("vinyasa_count", "hold_breaths"):
            if not _positive_or_none(row.get(field)):
                problems.append(f"position {pos!r}: {field} must be a positive whole number or null")
        by_section.setdefault(row.get("section_id"), []).append(row.get("sort_order"))
    for sid, orders in by_section.items():
        if sorted(orders) != list(range(1, len(orders) + 1)):
            problems.append(f"section {sid!r}: position sort_order must run 1..{len(orders)} with no gaps or repeats")
    for row in data["series"] + data["poses"] + data["assets"]:
        if row.get("review_status", "draft") not in REVIEW_STATUSES:
            problems.append(f"{row.get('id')!r}: unknown review_status {row.get('review_status')!r}")
    return problems


# --- loading ---------------------------------------------------------------------------
def _sync(model, existing, key, values, counts, name, *, refresh):
    """Create or (when refreshing a draft) update one row. Returns the row."""
    row = existing.get(key)
    if row is None:
        row = model(**values)
        db.session.add(row)
        existing[key] = row
        counts[name]["created"] += 1
        return row
    if not refresh:
        counts[name]["unchanged"] += 1
        return row
    if getattr(row, "review_status", "draft") != "draft":
        counts[name]["kept"] += 1
        return row
    changed = False
    for attr, value in values.items():
        if getattr(row, attr) != value:
            setattr(row, attr, value)
            changed = True
    counts[name]["updated" if changed else "unchanged"] += 1
    return row


def load_seed(data=None, *, refresh=False, assets_dir=ASSETS_DIR) -> dict:
    """Validate then load the seed. Returns {table: {created, updated, unchanged, kept}}.
    Does not commit. Raises SeedError, before any write, when the seed has problems."""
    data = read_seed() if data is None else data
    problems = validate_seed(data, assets_dir)
    if problems:
        raise SeedError(problems)

    counts = {name: {"created": 0, "updated": 0, "unchanged": 0, "kept": 0}
              for name in ("series", "sections", "assets", "poses", "positions")}
    session = db.session
    with session.no_autoflush:
        assets = {a.key: a for a in session.scalars(db.select(AshAsset))}
        for row in data["assets"]:
            _sync(AshAsset, assets, row["id"], {
                "key": row["id"], "kind": row.get("kind") or "original-schematic",
                "media_type": "image/svg+xml", "file_path": row["path"], "sha256": row["sha256"],
                "review_status": row.get("review_status", "draft"),
            }, counts, "assets", refresh=refresh)

        series = {s.slug: s for s in session.scalars(db.select(AshSeries))}
        for order, row in enumerate(data["series"], start=1):
            _sync(AshSeries, series, row["id"], {
                "slug": row["id"], "name": row["name"], "traditional_name": row.get("traditional_name"),
                "sort_order": order, "review_status": row.get("review_status", "draft"),
            }, counts, "series", refresh=refresh)
        session.flush()

        sections = {(s.series.slug, s.slug): s for s in session.scalars(db.select(AshSection))}
        section_by_seed_id = {}
        for row in data["sections"]:
            slug = row["id"].partition(":")[2]
            parent = series[row["series_id"]]
            made = _sync(AshSection, sections, (row["series_id"], slug), {
                "series": parent, "slug": slug, "name": row["name"], "sort_order": row["sort_order"],
                "review_status": "draft",
            }, counts, "sections", refresh=refresh)
            section_by_seed_id[row["id"]] = made
        session.flush()

        poses = {p.slug: p for p in session.scalars(db.select(AshPose))}
        for row in data["poses"]:
            text, loose = search_keys(row["sanskrit_name"], row["english_name"], row.get("search_name", ""))
            _sync(AshPose, poses, row["id"], {
                "slug": row["id"], "sanskrit_name": row["sanskrit_name"], "english_name": row["english_name"],
                "search_text": text, "search_loose": loose, "asset": assets[row["asset_id"]],
                "review_status": row.get("review_status", "draft"),
            }, counts, "poses", refresh=refresh)
        session.flush()

        positions = {p.source_key: p for p in session.scalars(db.select(AshPosition))}
        for row in data["positions"]:
            _sync(AshPosition, positions, row["id"], {
                "source_key": row["id"], "section": section_by_seed_id[row["section_id"]],
                "pose": poses[row["pose_id"]], "sort_order": row["sort_order"],
                "label": row.get("workbook_label"), "english_label": row["english_label"],
                "note": row.get("workbook_note") or "", "vinyasa_count": row.get("vinyasa_count"),
                "breath": row.get("breath"), "hold_breaths": row.get("hold_breaths"),
                "side": row.get("side"),
            }, counts, "positions", refresh=refresh)
        session.flush()
    return counts


def created_totals(counts) -> dict:
    """{table: rows created}, the shape `flask ashtanga load` prints."""
    return {name: c["created"] for name, c in counts.items()}
