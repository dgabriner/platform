"""Ashtanga seed: integrity of the packaged content, validation, and the idempotent loader."""
import copy
import json
import os

import pytest

from platform_app.apps.ashtanga import content
from platform_app.apps.ashtanga.models import AshAsset, AshPose, AshPosition, AshSection, AshSeries


def count(db, model):
    return db.session.scalar(db.select(db.func.count(model.id)))


def _seed():
    return copy.deepcopy(content.read_seed())


# --- the packaged files -----------------------------------------------------------------
def test_packaged_seed_is_valid_and_complete():
    data = content.read_seed()
    assert content.validate_seed(data) == []
    assert [len(data[k]) for k in ("series", "sections", "positions", "poses", "assets")] == [3, 15, 293, 153, 148]
    per_series = {}
    for row in data["positions"]:
        series = row["section_id"].split(":")[0]
        per_series[series] = per_series.get(series, 0) + 1
    assert per_series == {"primary": 98, "intermediate": 102, "advanced-a": 93}


def test_every_svg_file_is_registered_safe_and_unmodified():
    data = content.read_seed()
    registered = {row["path"] for row in data["assets"]}
    on_disk = {f"svg/{name}" for name in os.listdir(os.path.join(content.ASSETS_DIR, "svg"))}
    assert registered == on_disk
    for row in data["assets"]:
        path = os.path.join(content.ASSETS_DIR, row["path"])
        assert content.file_sha256(path) == row["sha256"]
        with open(path, "rb") as fh:
            assert not content._UNSAFE_SVG.search(fh.read()), row["path"]


def test_checksum_ignores_line_ending_style(tmp_path):
    lf, crlf = tmp_path / "a.svg", tmp_path / "b.svg"
    lf.write_bytes(b"<svg>\n<g/>\n</svg>\n")
    crlf.write_bytes(b"<svg>\r\n<g/>\r\n</svg>\r\n")
    assert content.file_sha256(lf) == content.file_sha256(crlf)


# --- validation -------------------------------------------------------------------------
def _problems_after(mutate):
    data = _seed()
    mutate(data)
    return content.validate_seed(data)


@pytest.mark.parametrize("mutate, expected", [
    (lambda d: d["positions"][0].update(pose_id="nope"), "unknown pose"),
    (lambda d: d["positions"][0].update(section_id="nope:x"), "unknown section"),
    (lambda d: d["poses"][0].update(asset_id="nope"), "unknown asset"),
    (lambda d: d["positions"][1].update(sort_order=1), "sort_order must run 1.."),
    (lambda d: d["positions"][0].update(breath="sideways"), "breath"),
    (lambda d: d["positions"][0].update(side="middle"), "side"),
    (lambda d: d["positions"][0].update(vinyasa_count=0), "vinyasa_count"),
    (lambda d: d["positions"][0].update(hold_breaths=-2), "hold_breaths"),
    (lambda d: d["poses"][0].update(sanskrit_name=" "), "both names"),
    (lambda d: d["poses"].append(dict(d["poses"][0])), "duplicate id"),
    (lambda d: d["assets"][0].update(sha256="0" * 64), "sha256"),
    (lambda d: d["assets"][0].update(path="../../etc/passwd"), "must be svg/"),
    (lambda d: d["assets"][0].update(path="svg/not-there.svg"), "is missing"),
    (lambda d: d["series"][0].update(review_status="published"), "review_status"),
    (lambda d: d.update(schema_version=2), "schema_version"),
])
def test_validate_seed_finds_each_problem(mutate, expected):
    problems = _problems_after(mutate)
    assert any(expected in p for p in problems), problems


def test_validate_rejects_a_script_in_an_svg(tmp_path):
    (tmp_path / "svg").mkdir()
    bad = tmp_path / "svg" / "evil.svg"
    bad.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
    data = _seed()
    data["assets"] = [{"id": "evil", "path": "svg/evil.svg", "sha256": content.file_sha256(bad),
                       "kind": "original-schematic", "review_status": "draft"}]
    assert any("script free" in p for p in content.validate_seed(data, str(tmp_path)))


def test_a_bad_seed_writes_nothing(app, db):
    data = _seed()
    data["positions"][5]["pose_id"] = "nope"
    with pytest.raises(content.SeedError) as err:
        content.load_seed(data)
    assert "unknown pose" in str(err.value)
    assert count(db, AshSeries) == count(db, AshPosition) == count(db, AshPose) == 0


# --- the loader -------------------------------------------------------------------------
def test_load_creates_the_normalized_model(app, db):
    counts = content.load_seed()
    db.session.commit()
    assert {k: v["created"] for k, v in counts.items()} == {
        "series": 3, "sections": 15, "assets": 148, "poses": 153, "positions": 293}
    assert count(db, AshPose) == 153 and count(db, AshAsset) == 148
    # a pose is stored once and reused: far fewer poses than positions
    shared = db.session.scalar(db.select(AshPose).where(AshPose.slug == "samasthitih"))
    assert len(shared.positions) == 12  # start and return of both sun salutations, in 3 series
    assert shared.asset is not None and shared.search_text and shared.search_loose
    # five poses share an illustration, so there are 148 assets for 153 poses
    assert db.session.scalar(db.select(db.func.count(db.distinct(AshPose.asset_id)))) == 148


def test_load_is_idempotent(app, db):
    content.load_seed()
    db.session.commit()
    second = content.load_seed()
    db.session.commit()
    assert all(c["created"] == c["updated"] == 0 for c in second.values())
    assert second["positions"]["unchanged"] == 293
    assert count(db, AshPosition) == 293


def test_order_and_references_are_intact(app, db):
    content.load_seed()
    db.session.commit()
    for section in db.session.scalars(db.select(AshSection)):
        assert [p.sort_order for p in section.positions] == list(range(1, len(section.positions) + 1))
    # nothing dangling: every position has a section with a series, and a pose
    orphans = db.session.scalar(db.select(db.func.count(AshPosition.id)).where(~AshPosition.pose.has()))
    assert orphans == 0
    names = {s.slug: [x.name for x in s.sections] for s in db.session.scalars(db.select(AshSeries))}
    assert names["primary"] == ["Sun Salutation A", "Sun Salutation B", "Standing Sequence", "Primary Series",
                                "Finishing Sequence"]


def test_unencoded_metadata_stays_null_never_zero(app, db):
    content.load_seed()
    db.session.commit()
    plain = db.session.scalar(db.select(AshPosition).where(AshPosition.source_key == "primary:standing:11"))
    assert plain.vinyasa_count is None and plain.breath is None and plain.hold_breaths is None and plain.side is None
    counted = db.session.scalar(db.select(AshPosition).where(AshPosition.source_key == "primary:sun-a:07"))
    assert (counted.vinyasa_count, counted.breath, counted.hold_breaths) == (6, "exhale", 5)


def test_reload_never_overwrites_an_existing_row_by_default(app, db):
    content.load_seed()
    pose = db.session.scalar(db.select(AshPose).where(AshPose.slug == "samasthitih"))
    pose.english_name = "A teacher's correction"
    db.session.commit()
    content.load_seed()
    db.session.commit()
    assert db.session.scalar(db.select(AshPose).where(AshPose.slug == "samasthitih")).english_name == \
        "A teacher's correction"


def test_refresh_updates_draft_rows_and_keeps_reviewed_ones(app, db):
    content.load_seed()
    drafted = db.session.scalar(db.select(AshPose).where(AshPose.slug == "samasthitih"))
    reviewed = db.session.scalar(db.select(AshPose).where(AshPose.slug == "utkatasana"))
    original = reviewed.english_name
    drafted.english_name = "edited draft"
    reviewed.english_name = "edited and reviewed"
    reviewed.review_status = "reviewed"
    db.session.commit()
    counts = content.load_seed(refresh=True)
    db.session.commit()
    assert db.session.scalar(db.select(AshPose).where(AshPose.slug == "samasthitih")).english_name == "Equal standing"
    kept = db.session.scalar(db.select(AshPose).where(AshPose.slug == "utkatasana"))
    assert kept.english_name == "edited and reviewed" != original
    assert counts["poses"]["updated"] == 1 and counts["poses"]["kept"] == 1


def test_seed_can_grow_with_another_series(app, db):
    """A later series is only data: new rows join the existing ones and nothing else moves."""
    content.load_seed()
    db.session.commit()
    data = _seed()
    data["series"].append({"id": "advanced-b", "name": "Advanced B Series", "traditional_name": "Sthira Bhaga",
                           "review_status": "draft"})
    data["sections"].append({"id": "advanced-b:main", "series_id": "advanced-b", "name": "Advanced B Series",
                             "sort_order": 1})
    data["positions"].append({"id": "advanced-b:main:01", "section_id": "advanced-b:main", "pose_id": "samasthitih",
                              "sort_order": 1, "workbook_label": None, "english_label": "Equal standing",
                              "workbook_note": "Stand evenly.", "vinyasa_count": None, "breath": None,
                              "hold_breaths": None, "side": None})
    counts = content.load_seed(data)
    db.session.commit()
    assert counts["series"]["created"] == 1 and counts["positions"]["created"] == 1
    assert count(db, AshSeries) == 4 and count(db, AshPose) == 153


def test_seed_json_is_utf8_with_diacritics_intact():
    with open(content.SEED_PATH, encoding="utf-8") as fh:
        text = json.load(fh)["poses"][0]["sanskrit_name"]
    assert text == "Samasthitiḥ"


# --- name folding -----------------------------------------------------------------------
@pytest.mark.parametrize("raw, folded", [
    ("Samasthitiḥ", "samasthitih"),
    ("Paścimottānāsana", "pascimottanasana"),
    ("Ūrdhva Dhanurāsana", "urdhva dhanurasana"),
    ("  Hand-to-big-toe: front ", "hand to big toe front"),
    ("", ""), (None, ""),
])
def test_fold(raw, folded):
    assert content.fold(raw) == folded


def test_common_spelling_variants_share_a_loose_key():
    keys = {content.loosen(content.fold(s)) for s in ("Paścimottānāsana", "paschimottanasana", "Pascimottanasanna")}
    assert len(keys) == 1


def test_refresh_keeps_a_section_that_was_moved_past_draft(app, db):
    content.load_seed()
    section = db.session.scalar(db.select(AshSection).where(AshSection.slug == "standing"))
    section.name = "Standing Poses"
    section.review_status = "reviewed"
    db.session.commit()
    counts = content.load_seed(refresh=True)
    db.session.commit()
    assert db.session.scalar(db.select(AshSection).where(AshSection.slug == "standing")).name == "Standing Poses"
    assert counts["sections"]["kept"] >= 1


def test_the_seed_has_no_en_or_em_dashes():
    with open(content.SEED_PATH, encoding="utf-8") as fh:
        text = fh.read()
    assert "\u2013" not in text and "\u2014" not in text


def test_cli_load_reports_a_refused_write_without_a_traceback(app, db):
    """A refresh that collides on a unique slot is a clean error and writes nothing."""
    runner = app.test_cli_runner()
    assert runner.invoke(args=["ashtanga", "load"]).exit_code == 0
    first, second = db.session.scalars(
        db.select(AshPosition).where(AshPosition.source_key.like("primary:sun-a:%")).order_by(AshPosition.sort_order).limit(2)).all()
    for position, slot in ((first, 99), (second, 1), (first, 2)):  # swap via a free slot
        position.sort_order = slot
        db.session.commit()
    result = runner.invoke(args=["ashtanga", "load", "--refresh"])
    assert result.exit_code == 1 and "Traceback" not in result.output and "Nothing was written" in result.output
