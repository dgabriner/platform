"""Pose details and licensed photos: packaged files, validation, loader, photo fetch and pages.
No test touches the network: the fetch runs with a fake fetcher and a tmp_path folder."""
import copy
import json
import re
import urllib.error

import pytest

from platform_app.apps.ashtanga import content, extras
from platform_app.apps.ashtanga.models import DRISHTI, AshPose, AshPoseDetail, AshPosePhoto

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def count(db, model):
    return db.session.scalar(db.select(db.func.count(model.id)))


@pytest.fixture()
def photo_dir(app, tmp_path):
    app.config["ASHTANGA_PHOTO_DIR"] = str(tmp_path / "photos")
    return tmp_path / "photos"


@pytest.fixture()
def loaded(app, db):
    content.load_seed()
    extras.load_extras()
    db.session.commit()


def _details(slug="samasthitih", **row):
    base = {"summary": "Stand tall.", "drishti": ["nasagra"], "how_to": ["Stand."], "cues": ["Breathe."]}
    base.update(row)
    return {"schema_version": 1, "content_status": "draft-test", "poses": {slug: base}}


def _photos(*rows):
    out = []
    for i, row in enumerate(rows or [{}], start=1):
        base = {"pose": "samasthitih", "rank": i, "source": "wikimedia-commons", "title": f"File:P{i}.jpg",
                "page_url": f"https://commons.wikimedia.org/wiki/File:P{i}.jpg",
                "thumb_url": f"https://upload.wikimedia.org/p{i}.jpg", "creator": "A. Person",
                "license": "CC BY-SA 4.0", "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
                "match": "exact"}
        base.update(row)
        out.append(base)
    return {"schema_version": 1, "photos": out}


# --- packaged files -----------------------------------------------------------------------
def test_packaged_files_are_valid_against_the_seed():
    pose_ids = {p["id"] for p in content.read_seed()["poses"]}
    assert extras.check_files(pose_ids) == []


def test_every_pose_has_details_and_drishti_keys_are_known():
    pose_ids = {p["id"] for p in content.read_seed()["poses"]}
    details = extras.read_json(extras.DETAILS_PATH)["poses"]
    assert set(details) == pose_ids
    for row in details.values():
        assert set(row.get("drishti") or []) <= set(DRISHTI)


def test_packaged_photos_are_free_licences_and_https():
    for row in extras.read_json(extras.PHOTOS_PATH)["photos"]:
        assert extras.license_ok(row["license"]), row
        assert "NC" not in row["license"] and "ND" not in row["license"]
        assert (row.get("thumb_url") or row["image_url"]).startswith("https://")


@pytest.mark.parametrize("path", [extras.DETAILS_PATH, extras.PHOTOS_PATH])
def test_packaged_files_have_no_en_or_em_dashes(path):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    assert "\u2013" not in text and "\u2014" not in text


# --- validation ---------------------------------------------------------------------------
@pytest.mark.parametrize("licence, ok", [
    ("CC BY-SA 4.0", True), ("CC BY 2.0", True), ("CC0", True), ("Public domain", True), ("PDM 1.0", True),
    ("CC BY-NC 2.0", False), ("CC BY-ND 4.0", False), ("CC BY-NC-SA 3.0", False), ("All rights reserved", False),
    ("", False), (None, False)])
def test_licence_rule(licence, ok):
    assert extras.license_ok(licence) is ok


def test_bad_details_and_photos_are_reported():
    poses = {"samasthitih"}
    assert extras.validate_details(_details(), poses) == []
    assert extras.validate_details(_details("nope"), poses)
    assert extras.validate_details(_details(drishti=["sky"]), poses)
    assert extras.validate_details(_details(cues=["ok", ""]), poses)
    assert extras.validate_details(_details(cues="not a list"), poses)
    assert extras.validate_photos(_photos(), poses) == []
    assert extras.validate_photos(_photos({"license": "CC BY-NC 2.0"}), poses)
    assert extras.validate_photos(_photos({"thumb_url": "http://x.org/a.jpg"}), poses)
    assert extras.validate_photos(_photos({"pose": "nope"}), poses)
    assert extras.validate_photos(_photos({"match": "maybe"}), poses)
    assert extras.validate_photos(_photos({"rank": 1}, {"rank": 1, "thumb_url": "https://u.org/b.jpg"}), poses)
    assert extras.validate_photos(_photos({"thumb_url": "https://user:pw@u.org/a.jpg"}), poses)


# --- loader -------------------------------------------------------------------------------
def test_load_extras_is_idempotent(app, db):
    content.load_seed()
    first = extras.load_extras()
    assert first["details"]["created"] == count(db, AshPoseDetail) > 0
    assert first["photos"]["created"] == count(db, AshPosePhoto)
    second = extras.load_extras()
    assert second["details"]["created"] == 0 and second["photos"]["created"] == 0


def test_a_bad_file_writes_nothing(app, db):
    content.load_seed()
    with pytest.raises(content.SeedError):
        extras.load_extras(_details(drishti=["sky"]), _photos())
    assert count(db, AshPoseDetail) == 0 and count(db, AshPosePhoto) == 0


def test_refresh_keeps_reviewed_details(app, db):
    content.load_seed()
    extras.load_extras(_details(), _photos())
    row = db.session.scalars(db.select(AshPoseDetail)).one()
    row.summary, row.review_status = "Teacher's words.", "reviewed"
    db.session.commit()
    counts = extras.load_extras(_details(summary="Changed."), _photos(), refresh=True)
    assert counts["details"]["kept"] == 1
    assert db.session.scalars(db.select(AshPoseDetail)).one().summary == "Teacher's words."


def test_cli_load_includes_details_and_photos(app, db):
    result = app.test_cli_runner().invoke(args=["ashtanga", "load"])
    assert result.exit_code == 0, result.output
    assert "details: created=" in result.output and "photos: created=" in result.output
    assert app.test_cli_runner().invoke(args=["ashtanga", "check"]).exit_code == 0


# --- photo fetch --------------------------------------------------------------------------
def test_fetch_stores_checked_images_and_records_failures(app, db, photo_dir):
    content.load_seed()
    extras.load_extras(_details(), _photos({}, {"thumb_url": "https://u.org/html"}, {"thumb_url": "https://u.org/png"}))
    db.session.commit()
    bodies = {"https://upload.wikimedia.org/p1.jpg": JPEG, "https://u.org/html": b"<html>nope</html>",
              "https://u.org/png": PNG}
    counts = extras.fetch_photos(fetcher=bodies.__getitem__, pause=0)
    assert counts == {"fetched": 2, "skipped": 0, "failed": 1}
    photos = db.session.scalars(db.select(AshPosePhoto).order_by(AshPosePhoto.rank)).all()
    assert photos[0].file_name.endswith(".jpg") and photos[0].media_type == "image/jpeg"
    assert photos[1].file_name is None and "not a JPEG" in photos[1].fetch_error
    assert photos[2].file_name.endswith(".png")
    assert len(list(photo_dir.iterdir())) == 2
    again = extras.fetch_photos(fetcher=bodies.__getitem__, pause=0)
    assert again["skipped"] == 2 and again["fetched"] == 0


def test_fetch_refuses_oversized_bodies(app, db, photo_dir):
    content.load_seed()
    extras.load_extras(_details(), _photos())
    big = JPEG + b"\x00" * extras.MAX_PHOTO_BYTES
    assert extras.fetch_photos(fetcher=lambda url: big, pause=0)["failed"] == 1


def test_fetch_waits_and_retries_when_rate_limited(app, db, photo_dir, monkeypatch):
    content.load_seed()
    extras.load_extras(_details(), _photos())
    db.session.commit()
    waits, calls = [], []
    monkeypatch.setattr(extras.time, "sleep", waits.append)

    def throttled(url):
        calls.append(url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(url, 429, "Too many requests", {"Retry-After": "7"}, None)
        return JPEG
    assert extras.fetch_photos(fetcher=throttled, pause=0)["fetched"] == 1
    assert len(calls) == 2 and waits == [7]


def test_fetch_gives_up_after_repeated_rate_limits(app, db, photo_dir, monkeypatch):
    content.load_seed()
    extras.load_extras(_details(), _photos())
    db.session.commit()
    monkeypatch.setattr(extras.time, "sleep", lambda s: None)

    def always_429(url):
        raise urllib.error.HTTPError(url, 429, "Too many requests", None, None)
    assert extras.fetch_photos(fetcher=always_429, pause=0)["failed"] == 1
    assert "429" in db.session.scalars(db.select(AshPosePhoto)).one().fetch_error


def test_packaged_commons_thumbnails_use_standard_widths():
    """Wikimedia throttles thumbnails at non-standard widths (https://w.wiki/GHai)."""
    rows = json.load(open(extras.PHOTOS_PATH, encoding="utf-8"))["photos"]
    sizes = {re.search(r"/(\d+)px-[^/]+$", r["thumb_url"]).group(1) for r in rows
             if "upload.wikimedia.org/wikipedia/commons/thumb/" in r.get("thumb_url", "")}
    assert sizes <= {"250", "330", "500", "960", "1280"}


def test_cli_fetch_needs_network_permission(app, db, photo_dir):
    app.config["CONNECTOR_ALLOW_NETWORK"] = False
    result = app.test_cli_runner().invoke(args=["ashtanga", "fetch-photos"])
    assert result.exit_code == 1 and "--allow-network" in result.output


def test_cli_fetch_passes_pause_and_hints_at_retry(app, db, photo_dir, monkeypatch):
    seen = {}

    def fake_fetch(**kwargs):
        seen.update(kwargs)
        return {"fetched": 1, "skipped": 0, "failed": 2}
    monkeypatch.setattr(extras, "fetch_photos", fake_fetch)
    result = app.test_cli_runner().invoke(args=["ashtanga", "fetch-photos", "--allow-network", "--pause", "3"])
    assert result.exit_code == 0 and seen["pause"] == 3.0
    assert "failed=2" in result.output and "Run the command again later" in result.output
    bad = app.test_cli_runner().invoke(args=["ashtanga", "fetch-photos", "--allow-network", "--pause", "-1"])
    assert bad.exit_code != 0


def test_default_fetcher_refuses_plain_http():
    with pytest.raises(ValueError):
        extras.http_get("http://upload.wikimedia.org/x.jpg")


# --- pages --------------------------------------------------------------------------------
def _with_photo(db, slug="samasthitih", hidden=False):
    content.load_seed()
    extras.load_extras(_details(slug, drishti=["nasagra", "urdhva"], modifications=["Use a wall."],
                                cautions=["Mind the knees."], preparatory=["tadasana", "uttanasana"]),
                       _photos({"pose": slug}, {"pose": slug, "match": "base-pose", "thumb_url": "https://u.org/2.png"}))
    db.session.commit()
    extras.fetch_photos(fetcher=lambda url: PNG if url.endswith(".png") else JPEG, pause=0)
    pose = db.session.scalars(db.select(AshPose).where(AshPose.slug == slug)).one()
    if hidden:
        for p in pose.photos:
            p.hidden = True
        db.session.commit()
    return pose


def test_pose_page_shows_photo_credit_and_guide(client, login, viewer, db, photo_dir):
    pose = _with_photo(db)
    login(viewer)
    html = client.get(f"/ashtanga/poses/{pose.slug}").get_data(as_text=True)
    assert 'class="ash-photo ash-photo-lead"' in html and "A. Person" in html and "CC BY-SA 4.0" in html
    assert "via Wikimedia Commons" in html
    assert "Shows the base pose" in html  # the backup photo is labelled
    assert "Tip of the nose" in html and "Upward" in html
    assert "Use a wall." in html and "Mind the knees." in html
    assert 'href="/ashtanga/poses/uttanasana"' in html  # preparatory slug links to the pose
    assert "tadasana" in html  # an unknown preparatory pose stays as plain text
    photo_id = pose.photos[0].id
    r = client.get(f"/ashtanga/photos/{photo_id}")
    assert r.status_code == 200 and r.mimetype == "image/jpeg" and r.data == JPEG
    assert r.headers["X-Content-Type-Options"] == "nosniff" and "sandbox" in r.headers["Content-Security-Policy"]
    assert client.get(f"/ashtanga/photos/{photo_id}", headers={"If-None-Match": f'"{pose.photos[0].sha256}"'}).status_code == 304


def test_section_walk_shows_photo_and_drishti(client, login, viewer, db, photo_dir):
    _with_photo(db)
    login(viewer)
    html = client.get("/ashtanga/series/primary/sun-a").get_data(as_text=True)
    assert 'class="ash-thumb"' in html and "ash-step-gaze" in html


def test_hidden_missing_and_unknown_photos_are_404(client, login, viewer, db, photo_dir):
    pose = _with_photo(db, hidden=True)
    login(viewer)
    assert client.get(f"/ashtanga/photos/{pose.photos[0].id}").status_code == 404
    assert "ash-photo-lead" not in client.get(f"/ashtanga/poses/{pose.slug}").get_data(as_text=True)
    assert client.get("/ashtanga/photos/999999").status_code == 404
    pose.photos[0].hidden = False
    pose.photos[0].file_name = "../" + pose.photos[0].file_name
    db.session.commit()
    assert client.get(f"/ashtanga/photos/{pose.photos[0].id}").status_code == 404


def test_photo_route_needs_sign_in_by_default(client, db, photo_dir):
    pose = _with_photo(db)
    assert client.get(f"/ashtanga/photos/{pose.photos[0].id}").status_code in (302, 401)


def test_pose_without_details_or_photos_still_renders(client, login, viewer, db, photo_dir):
    content.load_seed()
    extras.load_extras(_details(), copy.deepcopy({"schema_version": 1, "photos": []}))
    db.session.commit()
    login(viewer)
    r = client.get("/ashtanga/poses/uttanasana")
    assert r.status_code == 200 and "Practice guide" not in r.get_data(as_text=True)
