"""Fixture-backed macro series: seed and refresh_series load them once (no network)."""
import json

import pytest

from platform_app.apps.worlddata.macro_series import (
    FIXTURE_PATH,
    SPREAD_EXTERNAL_ID,
    SPREAD_SOURCE,
    ensure_macro_series,
    fred_fixture_transport,
    recompute_yield_spread,
)
from platform_app.core.jobs import enqueue, run_pending
from platform_app.core.models import Observation, Series


def _bundle():
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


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


def test_seed_loads_macro_fixtures_idempotently(app, db):
    """Each catalog series gets source, units, frequency, source URL, and fixture points once."""
    assert app.config["CONNECTOR_ALLOW_NETWORK"] is False
    assert app.config["FRED_API_KEY"] is None
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    bundle = _bundle()
    assert set(bundle)  # fixture is not empty
    counts = {}
    for external_id, payload in bundle.items():
        s = _series(db, "fred", external_id)
        meta = payload["series"]["seriess"][0]
        assert s.title == meta["title"]
        assert s.units == meta["units"]
        assert s.frequency == meta["frequency"]
        assert s.meta["source_url"] == f"https://fred.stlouisfed.org/series/{external_id}"
        points = _points(db, s.id)
        assert points == _expected_points(payload)
        counts[external_id] = len(points)
    spread = _series(db, SPREAD_SOURCE, SPREAD_EXTERNAL_ID)
    spread_n = len(_points(db, spread.id))
    assert spread.units == "Percent" and spread.frequency == "Daily"
    assert "fred:DGS10" in spread.meta["formula"] and "fred:DGS2" in spread.meta["formula"]
    assert spread.meta["source_url"].startswith("computed from ")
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
    for external_id, n in counts.items():
        s = _series(db, "fred", external_id)
        assert len(_points(db, s.id)) == n
    assert len(_points(db, _series(db, SPREAD_SOURCE, SPREAD_EXTERNAL_ID).id)) == spread_n
    assert app.config["FRED_API_KEY"] is None


def test_portfolio_tiles_include_seeded_macros(client, login, viewer, db):
    """Portfolio macro tiles read the same stored series (no cross-app import)."""
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    login(viewer)
    html = client.get("/portfolio/").get_data(as_text=True)
    for key in (
        "fred:CPIAUCSL", "fred:PCEPILFE", "fred:UNRATE", "fred:DGS2", "fred:DGS10",
        "derived:DGS10_MINUS_DGS2", "fred:FEDFUNDS", "fred:A191RL1Q225SBEA", "fred:INDPRO",
        "fred:DTWEXBGS", "fred:DCOILWTICO", "fred:DCOILBRENTEU", "fred:DHHNGSP",
    ):
        assert f'data-series-key="{key}"' in html


def test_yield_spread_is_ten_minus_two(app, db):
    ensure_macro_series()
    db.session.commit()
    ten = {d: v for d, v in _points(db, _series(db, "fred", "DGS10").id)}
    two = {d: v for d, v in _points(db, _series(db, "fred", "DGS2").id)}
    spread_rows = _points(db, _series(db, SPREAD_SOURCE, SPREAD_EXTERNAL_ID).id)
    common = sorted(set(ten) & set(two))
    assert [d for d, _v in spread_rows] == common
    for d, value in spread_rows:
        assert value == pytest.approx(ten[d] - two[d])
    # A hand edit of the 10y must flow into the spread on recompute (not a frozen fake file).
    ten_row = db.session.execute(
        db.select(Observation).filter_by(series_id=_series(db, "fred", "DGS10").id)
        .order_by(Observation.date)).scalars().first()
    ten_row.value = ten_row.value + 1.0
    db.session.commit()
    recompute_yield_spread()
    db.session.commit()
    updated = dict(_points(db, _series(db, SPREAD_SOURCE, SPREAD_EXTERNAL_ID).id))
    assert updated[ten_row.date.isoformat()] == pytest.approx(ten_row.value - two[ten_row.date.isoformat()])


def test_refresh_series_job_reloads_fixture_without_new_rows(app, db):
    ensure_macro_series()
    db.session.commit()
    s = _series(db, "fred", "DCOILWTICO")
    before = len(_points(db, s.id))
    with fred_fixture_transport():
        job = enqueue("refresh_series", series_id=s.id, full=True, trigger="test")
        assert run_pending() == 1
    db.session.refresh(job)
    assert job.status == "done"
    assert job.result["status"] == "ok"
    assert job.result["rows_upserted"] == 0
    assert len(_points(db, s.id)) == before
    with fred_fixture_transport():
        again = enqueue("refresh_series", series_id=s.id, full=True, trigger="test")
        assert run_pending() == 1
    db.session.refresh(again)
    assert again.result["rows_upserted"] == 0
    assert len(_points(db, s.id)) == before
