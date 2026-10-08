"""Macro definitions on seed, and example fixtures only on the refresh path (no network)."""
import json
from xml.etree import ElementTree as ET

import pytest

from platform_app.apps.worlddata.macro_series import (
    FIXTURE_PATH,
    MACRO_DEFINITIONS,
    SPREAD_EXTERNAL_ID,
    SPREAD_SOURCE,
    fred_fixture_transport,
    load_bundle,
    recompute_yield_spread,
)
from platform_app.apps.worlddata.rss import FIXTURE_DIR, parse_rss
from platform_app.core.data.refresh import add_series, refresh_series
from platform_app.core.jobs import enqueue, run_pending
from platform_app.core.models import Observation, Series

EXAMPLE_RSS = ("fed_press_all.xml", "bls_latest.xml", "bbc_business.xml")


def _series(db, source, external_id):
    return db.session.execute(
        db.select(Series).filter_by(source=source, external_id=external_id)).scalar_one()


def _points(db, series_id):
    rows = db.session.execute(
        db.select(Observation).filter_by(series_id=series_id).order_by(Observation.date)).scalars().all()
    return [(r.date.isoformat(), r.value) for r in rows]


def _expected_points(payload):
    out = []
    for row in payload["observations"]["observations"]:
        raw = (row.get("value") or "").strip()
        if raw in ("", "."):
            continue
        out.append((row["date"], float(raw)))
    return out


def _example_rss_titles():
    titles = set()
    for name in EXAMPLE_RSS:
        text = (FIXTURE_DIR / name).read_text(encoding="utf-8")
        root = ET.fromstring(text)
        example = next((el.text for el in root if el.tag == "example"), None)
        assert example == "true", name
        titles.update(item["title"] for item in parse_rss(text))
    return titles


def test_example_fixtures_are_marked():
    raw = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    assert raw["example"] is True
    assert set(load_bundle()) == {row[0] for row in MACRO_DEFINITIONS}
    assert _example_rss_titles()


def test_seed_registers_definitions_without_observations(app, db):
    """Definitions only. No fixture observations, and the example key is not left on the row."""
    assert app.config["CONNECTOR_ALLOW_NETWORK"] is False
    assert app.config["FRED_API_KEY"] is None
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    for external_id, title, units, frequency in MACRO_DEFINITIONS:
        s = _series(db, "fred", external_id)
        assert s.title == title
        assert s.units == units and s.frequency == frequency
        assert s.meta["source_url"] == f"https://fred.stlouisfed.org/series/{external_id}"
        assert not s.meta.get("example")
        assert _points(db, s.id) == []
    spread = _series(db, SPREAD_SOURCE, SPREAD_EXTERNAL_ID)
    assert spread.units == "Percent" and spread.frequency == "Daily"
    assert spread.meta["formula"] == "fred:DGS10 - fred:DGS2"
    assert spread.meta["source_url"].startswith("computed from ")
    assert not spread.meta.get("example")
    assert _points(db, spread.id) == []
    assert db.session.execute(
        db.select(Series).filter_by(source="fred", external_id="T10Y2Y")).scalar() is None
    assert db.session.execute(
        db.select(Series).filter_by(source="fake", external_id=SPREAD_EXTERNAL_ID)).scalar() is None
    from platform_app.apps.worlddata.models.series_link import SeriesLink
    from platform_app.apps.worlddata.models.thesis import Thesis
    from platform_app.apps.worlddata.seed_data import OIL_THESIS, RATES_THESIS
    oil = db.session.execute(db.select(Thesis).where(Thesis.title == OIL_THESIS["title"])).scalar_one()
    wti = _series(db, "fred", "DCOILWTICO")
    assert db.session.execute(
        db.select(SeriesLink.id).where(SeriesLink.thesis_id == oil.id, SeriesLink.series_id == wti.id)
    ).first()
    rates = db.session.execute(
        db.select(Thesis).where(Thesis.title == RATES_THESIS["title"])).scalar_one()
    assert db.session.execute(
        db.select(SeriesLink.id).where(
            SeriesLink.thesis_id == rates.id, SeriesLink.series_id == spread.id)).first()
    seed()
    db.session.commit()
    for external_id, *_rest in MACRO_DEFINITIONS:
        assert _points(db, _series(db, "fred", external_id).id) == []
    assert _points(db, _series(db, SPREAD_SOURCE, SPREAD_EXTERNAL_ID).id) == []
    assert app.config["FRED_API_KEY"] is None


def test_seed_does_not_copy_example_fixture_values(app, db):
    """No seeded series or news item carries example fixture values unless marked example."""
    from platform_app.apps.worlddata import seed
    from platform_app.apps.worlddata.models.news_item import NewsItem
    seed()
    db.session.commit()
    banned = set()
    for external_id, payload in load_bundle().items():
        for date_s, value in _expected_points(payload):
            banned.add((external_id, date_s, value))
    titles = _example_rss_titles()
    for series in db.session.execute(db.select(Series)).scalars():
        if (series.meta or {}).get("example") is True:
            continue
        for date_s, value in _points(db, series.id):
            assert (series.external_id, date_s, value) not in banned
    for item in db.session.execute(db.select(NewsItem)).scalars():
        assert item.title not in titles


def test_portfolio_tiles_wait_without_numbers(client, login, viewer, db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    login(viewer)
    html = client.get("/portfolio/").get_data(as_text=True)
    for external_id, *_rest in MACRO_DEFINITIONS:
        assert f'data-series-key="fred:{external_id}"' in html
    assert 'data-series-key="derived:DGS10_MINUS_DGS2"' in html
    assert "Waiting on a live fetch" in html
    assert "Waiting on source series" in html
    for _ext, payload in load_bundle().items():
        for _date_s, value in _expected_points(payload):
            assert f"{value:.2f}" not in html


def test_yield_spread_is_computed_from_refreshed_yields(app, db):
    """Example fixture observations stay in this test. The spread is DGS10 minus DGS2."""
    with fred_fixture_transport():
        for external_id in ("DGS10", "DGS2"):
            series, _created, _note = add_series("fred", external_id)
            assert refresh_series(series, trigger="test").status == "ok"
    recompute_yield_spread()
    db.session.commit()
    ten = {d: v for d, v in _points(db, _series(db, "fred", "DGS10").id)}
    two = {d: v for d, v in _points(db, _series(db, "fred", "DGS2").id)}
    spread_rows = _points(db, _series(db, SPREAD_SOURCE, SPREAD_EXTERNAL_ID).id)
    assert [d for d, _v in spread_rows] == sorted(set(ten) & set(two))
    for d, value in spread_rows:
        assert value == pytest.approx(ten[d] - two[d])
    ten_row = db.session.execute(
        db.select(Observation).filter_by(series_id=_series(db, "fred", "DGS10").id)
        .order_by(Observation.date)).scalars().first()
    ten_row.value = ten_row.value + 1.0
    db.session.commit()
    recompute_yield_spread()
    db.session.commit()
    updated = dict(_points(db, _series(db, SPREAD_SOURCE, SPREAD_EXTERNAL_ID).id))
    assert updated[ten_row.date.isoformat()] == pytest.approx(
        ten_row.value - two[ten_row.date.isoformat()])


def test_refresh_series_job_loads_example_fixture_once(app, db):
    with fred_fixture_transport():
        series, _created, _note = add_series("fred", "DCOILWTICO")
        job = enqueue("refresh_series", series_id=series.id, full=True, trigger="test")
        assert run_pending() == 1
    db.session.refresh(job)
    assert job.status == "done" and job.result["status"] == "ok"
    expected = _expected_points(load_bundle()["DCOILWTICO"])
    assert _points(db, series.id) == expected
    assert job.result["rows_upserted"] == len(expected)
    with fred_fixture_transport():
        again = enqueue("refresh_series", series_id=series.id, full=True, trigger="test")
        assert run_pending() == 1
    db.session.refresh(again)
    assert again.result["rows_upserted"] == 0
    assert _points(db, series.id) == expected
