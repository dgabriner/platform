"""Pose details and pose photos: validation, the idempotent loader and the photo fetch.

Two more packaged files sit beside the main seed:

* `data/ashtanga_details_v1.json`: per pose drishti, how to, cues, modifications, cautions,
  preparatory poses, benefits and common mistakes. Draft guidance, written to be reviewed.
* `data/ashtanga_photos_v1.json`: freely licensed photographs (Wikimedia Commons, Openverse), up to
  a few per pose in rank order, with creator, licence and the page they came from.

`load_extras()` follows the same rules as `content.load_seed()`: validate everything first and write
nothing on a problem, insert only by default, `refresh=True` rewrites only rows still marked draft,
and the caller commits. It runs after `load_seed()`, because rows point at poses by slug.

Photo bytes never go in git or the database. `fetch_photos()` downloads each photo's `download_url`
once into the photo folder as `<sha256>.<ext>`, checks it really is a JPEG, PNG or WebP under the
size limit, and records the file name and checksum. A failed download is recorded on the row and
the next ranked photo is the backup. The fetch is a live network call, so the CLI refuses it unless
CONNECTOR_ALLOW_NETWORK is on or the operator passes --allow-network.
"""
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from flask import current_app

from platform_app.apps.ashtanga.content import APP_DIR, SLUG_RE, SeedError, _is_blank, _sync
from platform_app.apps.ashtanga.models import DRISHTI, PHOTO_MATCHES, REVIEW_STATUSES, AshPose, AshPoseDetail, AshPosePhoto
from platform_app.core.extensions import db
from platform_app.core.numbers import NotFiniteError, parse_finite
from platform_app.core.utils import utcnow

DETAILS_PATH = os.path.join(APP_DIR, "data", "ashtanga_details_v1.json")
PHOTOS_PATH = os.path.join(APP_DIR, "data", "ashtanga_photos_v1.json")
SUPPORTED_SCHEMA = 1

LIST_FIELDS = ("how_to", "cues", "modifications", "cautions", "preparatory", "benefits", "common_mistakes")
TEXT_FIELDS = ("summary", "drishti_note", "vinyasa_entry")
MAX_ITEM = 400
MAX_ITEMS = 12

# Free licences only: public domain, CC0, CC BY and CC BY-SA. Nothing non-commercial or no-derivatives.
_LICENSE_OK = re.compile(r"^(cc0( 1\.0)?|public domain|pdm( 1\.0)?|cc by( \d\.\d)?( [a-z]+)?|cc by-sa( \d\.\d)?( [a-z]+)?)$",
                         re.IGNORECASE)
MAX_PHOTO_BYTES = 5 * 1024 * 1024
RATE_LIMIT_RETRIES = 2  # extra tries after an HTTP 429
MAX_RETRY_WAIT = 120  # seconds
PHOTO_NAME_RE = re.compile(r"[0-9a-f]{64}\.(jpg|png|webp)")
PHOTO_TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
USER_AGENT = "PlatformAshtanga/1.0 (reference photos; licence checked)"


def read_json(path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)  # finite-ok: bundled seed files in git, no numbers beyond small ranks


def photo_key(pose_slug, url) -> str:
    return hashlib.sha256(f"{pose_slug}|{url}".encode()).hexdigest()


def license_ok(name) -> bool:
    return isinstance(name, str) and bool(_LICENSE_OK.fullmatch(name.strip()))


def _https(url) -> bool:
    if not isinstance(url, str) or len(url) > 1000:
        return False
    parts = urlsplit(url)
    return parts.scheme == "https" and bool(parts.hostname) and not parts.username and not parts.password


# --- validation --------------------------------------------------------------------------
def validate_details(data, pose_ids) -> list[str]:
    problems = []
    if not isinstance(data, dict) or data.get("schema_version") != SUPPORTED_SCHEMA:
        return [f"details: schema_version must be {SUPPORTED_SCHEMA}"]
    poses = data.get("poses")
    if not isinstance(poses, dict):
        return ["details: poses is missing or not an object"]
    for slug, row in poses.items():
        where = f"details {slug!r}"
        if slug not in pose_ids:
            problems.append(f"{where}: unknown pose")
        if not isinstance(row, dict):
            problems.append(f"{where}: not an object")
            continue
        for field in TEXT_FIELDS:
            value = row.get(field)
            if value is not None and (not isinstance(value, str) or len(value) > 2000):
                problems.append(f"{where}: {field} must be text under 2000 characters")
        drishti = row.get("drishti") or []
        if not isinstance(drishti, list) or any(k not in DRISHTI for k in drishti):
            problems.append(f"{where}: drishti must be a list of {sorted(DRISHTI)}")
        for field in LIST_FIELDS:
            items = row.get(field) or []
            if not isinstance(items, list) or len(items) > MAX_ITEMS or any(
                    _is_blank(i) or len(i) > MAX_ITEM for i in items):
                problems.append(f"{where}: {field} must be a list of up to {MAX_ITEMS} short texts")
        if row.get("review_status", "draft") not in REVIEW_STATUSES:
            problems.append(f"{where}: unknown review_status {row.get('review_status')!r}")
    return problems


def validate_photos(data, pose_ids) -> list[str]:
    problems = []
    if not isinstance(data, dict) or data.get("schema_version") != SUPPORTED_SCHEMA:
        return [f"photos: schema_version must be {SUPPORTED_SCHEMA}"]
    photos = data.get("photos")
    if not isinstance(photos, list):
        return ["photos: photos is missing or not a list"]
    seen_rank, seen_key = set(), set()
    for i, row in enumerate(photos):
        where = f"photo #{i + 1}"
        if not isinstance(row, dict):
            problems.append(f"{where}: not an object")
            continue
        pose = row.get("pose")
        where = f"photo #{i + 1} ({pose})"
        if pose not in pose_ids:
            problems.append(f"{where}: unknown pose")
        rank = row.get("rank")
        if not isinstance(rank, int) or isinstance(rank, bool) or rank < 1:
            problems.append(f"{where}: rank must be a positive whole number")
        elif (pose, rank) in seen_rank:
            problems.append(f"{where}: duplicate rank {rank}")
        seen_rank.add((pose, rank))
        url = row.get("thumb_url") or row.get("image_url")
        if not _https(url) or not _https(row.get("page_url")):
            problems.append(f"{where}: page_url and thumb_url or image_url must be https links")
        elif (pose, url) in seen_key:
            problems.append(f"{where}: the same photo is listed twice")
        seen_key.add((pose, url))
        if row.get("license_url") and not _https(row["license_url"]):
            problems.append(f"{where}: license_url must be an https link")
        if not license_ok(row.get("license")):
            problems.append(f"{where}: licence {row.get('license')!r} is not CC0, public domain, CC BY or CC BY-SA")
        if row.get("match", "exact") not in PHOTO_MATCHES:
            problems.append(f"{where}: match must be one of {PHOTO_MATCHES}")
        if _is_blank(row.get("source")) or len(row.get("source", "")) > 60:
            problems.append(f"{where}: source is required")
        for field, limit in (("title", 300), ("creator", 300), ("note", 300)):
            value = row.get(field)
            if value is not None and (not isinstance(value, str) or len(value) > limit):
                problems.append(f"{where}: {field} must be text under {limit} characters")
    return problems


def check_files(seed_pose_ids) -> list[str]:
    """Validate both packaged files against the main seed's pose ids. Writes nothing."""
    return (validate_details(read_json(DETAILS_PATH), seed_pose_ids)
            + validate_photos(read_json(PHOTOS_PATH), seed_pose_ids))


# --- loading -----------------------------------------------------------------------------
def _clean(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def load_extras(details=None, photos=None, *, refresh=False) -> dict:
    """Load details and photos for poses already in the database. Returns {table: counts}.
    Raises SeedError, before any write, when either file has a problem. Does not commit."""
    details = read_json(DETAILS_PATH) if details is None else details
    photos = read_json(PHOTOS_PATH) if photos is None else photos
    session = db.session
    poses = {p.slug: p for p in session.scalars(db.select(AshPose))}
    problems = validate_details(details, poses) + validate_photos(photos, poses)
    if problems:
        raise SeedError(problems)

    counts = {name: {"created": 0, "updated": 0, "unchanged": 0, "kept": 0} for name in ("details", "photos")}
    with session.no_autoflush:
        existing = {d.pose.slug: d for d in session.scalars(db.select(AshPoseDetail))}
        for slug, row in details["poses"].items():
            values = {"pose": poses[slug], "drishti": ",".join(row.get("drishti") or []) or None,
                      "source": (_clean(details.get("content_status")) or "draft")[:60],
                      "review_status": row.get("review_status", "draft")}
            values.update({f: _clean(row.get(f)) for f in TEXT_FIELDS})
            values.update({f: [i.strip() for i in row.get(f) or []] for f in LIST_FIELDS})
            _sync(AshPoseDetail, existing, slug, values, counts, "details", refresh=refresh)

        existing = {p.source_key: p for p in session.scalars(db.select(AshPosePhoto))}
        for row in photos["photos"]:
            url = row.get("thumb_url") or row["image_url"]
            key = photo_key(row["pose"], url)
            _sync(AshPosePhoto, existing, key, {
                "source_key": key, "pose": poses[row["pose"]], "rank": row["rank"],
                "source": row["source"].strip(), "title": _clean(row.get("title")), "page_url": row["page_url"],
                "download_url": url, "creator": _clean(row.get("creator")), "license": row["license"].strip(),
                "license_url": _clean(row.get("license_url")), "match": row.get("match", "exact"),
                "note": _clean(row.get("note")), "review_status": row.get("review_status", "draft"),
            }, counts, "photos", refresh=refresh)
        session.flush()
    return counts


# --- photo files -------------------------------------------------------------------------
def photo_dir() -> str:
    return current_app.config.get("ASHTANGA_PHOTO_DIR") or os.path.join(current_app.instance_path, "ashtanga_photos")


def sniff(body: bytes):
    """The file extension for a JPEG, PNG or WebP body, else None. Checks the bytes, not headers."""
    if body[:3] == b"\xff\xd8\xff":
        return "jpg"
    if body[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "webp"
    return None


def http_get(url, timeout=30) -> bytes:
    """Default fetcher. https only, a plain User-Agent, at most MAX_PHOTO_BYTES read."""
    if not _https(url):
        raise ValueError("not an https link")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "image/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (https checked above)
        if not _https(resp.geturl()):
            raise ValueError("redirected away from https")
        body = resp.read(MAX_PHOTO_BYTES + 1)
    return body


def store_photo(photo, body, folder) -> None:
    if len(body) > MAX_PHOTO_BYTES:
        raise ValueError(f"larger than {MAX_PHOTO_BYTES // (1024 * 1024)} MB")
    ext = sniff(body)
    if ext is None:
        raise ValueError("not a JPEG, PNG or WebP image")
    digest = hashlib.sha256(body).hexdigest()
    name = f"{digest}.{ext}"
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, name)
    if not os.path.isfile(target):
        tmp = target + ".part"
        with open(tmp, "wb") as fh:
            fh.write(body)
        os.replace(tmp, target)
    photo.file_name, photo.sha256, photo.media_type = name, digest, PHOTO_TYPES[ext]
    photo.byte_size, photo.fetched_at, photo.fetch_error = len(body), utcnow(), None


def _retry_after(exc):
    """Seconds the host asked us to wait (Retry-After in seconds), or None."""
    try:
        seconds = parse_finite((exc.headers or {}).get("Retry-After"), min=0)
    except NotFiniteError:
        return None
    return seconds or None


def _fetch_with_backoff(fetcher, url, retry_wait):
    """Call the fetcher, waiting and retrying when the host says HTTP 429 (Wikimedia throttles bursts)."""
    for attempt in range(RATE_LIMIT_RETRIES + 1):
        try:
            return fetcher(url)
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == RATE_LIMIT_RETRIES:
                raise
            time.sleep(min(_retry_after(exc) or retry_wait * (attempt + 1), MAX_RETRY_WAIT))
    raise AssertionError("unreachable")


def fetch_photos(*, fetcher=http_get, folder=None, force=False, pose_slug=None, pause=1.0, retry_wait=20,
                 on_progress=None) -> dict:
    """Download every photo that has no stored copy yet (or all of them with force). Each photo is
    committed as it lands, so an interrupted run keeps what it got. Returns counts."""
    folder = folder or photo_dir()
    query = db.select(AshPosePhoto).join(AshPose).order_by(AshPose.slug, AshPosePhoto.rank)
    if pose_slug:
        query = query.where(AshPose.slug == pose_slug)
    counts = {"fetched": 0, "skipped": 0, "failed": 0}
    for photo in db.session.scalars(query).all():
        stored = photo.file_name and os.path.isfile(os.path.join(folder, photo.file_name))
        if stored and not force:
            counts["skipped"] += 1
            continue
        try:
            store_photo(photo, _fetch_with_backoff(fetcher, photo.download_url, retry_wait), folder)
            counts["fetched"] += 1
        except Exception as exc:  # noqa: BLE001 (any failure is recorded on the row; the backup photo covers it)
            photo.fetch_error = f"{type(exc).__name__}: {exc}"[:300]
            photo.file_name = None
            counts["failed"] += 1
        db.session.commit()
        if on_progress:
            on_progress(photo, counts)
        if pause:
            time.sleep(pause)
    return counts


def photo_path(photo):
    """Full path of a photo's stored copy, or None when it is missing or the name is not ours."""
    if not photo or not photo.file_name or not PHOTO_NAME_RE.fullmatch(photo.file_name):
        return None
    base = os.path.realpath(photo_dir())
    full = os.path.realpath(os.path.join(base, photo.file_name))
    if os.path.commonpath([base, full]) != base or not os.path.isfile(full):
        return None
    return full


def slug_ok(value) -> bool:
    return bool(SLUG_RE.fullmatch(value or ""))
