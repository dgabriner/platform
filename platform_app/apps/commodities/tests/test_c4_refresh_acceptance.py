"""C4 acceptance: fixture refresh fills 2+ years for 20+ catalog commodities. Offline only."""
import os

import pytest

from platform_app.apps.commodities.sources import CATALOG, ensure_catalog_series
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.data.refresh import refresh_series
from platform_app.core.extensions import db
from platform_app.core.models import Observation, Series, SeriesSchedule

FIX = os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "tests", "fixtures",
                   "pinksheet", "monthly_sample.xlsx")
FIX = os.path.normpath(FIX)
PATH = "/en/doc/pinksheet/CMO-Historical-Data-Monthly.xlsx"
URL = f"https://thedocs.worldbank.org{PATH}"


@pytest.fixture()
def pink_transport(app):
    t = FakeTransport()
    app.extensions["connector_transport"] = t
    app.extensions["connector_sleep"] = t.sleep
    app.config["PINKSHEET_WORKBOOK_URL"] = URL
    with open(FIX, "rb") as fh:
        body = fh.read()
    t.add(PATH, body=body,
          headers={"content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"})
    return t


def test_catalog_has_twenty_plus_unique_series():
    keys = {(row[3], row[4]) for row in CATALOG}
    assert len(CATALOG) >= 20
    assert len(keys) >= 16  # several commodities may share a series


def test_ensure_catalog_series_sets_daily_schedules(app, db):
    rows = ensure_catalog_series(with_schedules=True, commit=True)
    assert len(rows) >= 16
    for s in rows:
        sched = db.session.execute(db.select(SeriesSchedule).filter_by(series_id=s.id)).scalar()
        assert sched is not None and sched.enabled and sched.interval_seconds == 86400


def test_fixture_refresh_fills_two_plus_years_for_twenty_plus(app, db, pink_transport):
    series_list = ensure_catalog_series(with_schedules=True, commit=True)
    assert len(series_list) >= 16
    # Refresh every unique catalog series from the Pink Sheet fixture
    ok = 0
    for s in series_list:
        run = refresh_series(s, trigger="c4-test", full=True)
        assert run.status == "ok", (s.key, run.status, run.error)
        n = db.session.execute(db.select(db.func.count(Observation.id)).filter_by(
            series_id=s.id)).scalar()
        # 30 monthly points = 2.5 years
        assert n >= 24, (s.key, n)
        ok += 1
    assert ok >= 16
    # Commodity count in catalog is 20+
    assert len(CATALOG) >= 20
    # Every catalog commodity's (source, external_id) has observations
    for row in CATALOG:
        source, external_id = row[3], row[4]
        s = db.session.execute(db.select(Series).filter_by(source=source, external_id=external_id)).scalar()
        assert s is not None
        n = db.session.execute(db.select(db.func.count(Observation.id)).filter_by(
            series_id=s.id)).scalar()
        assert n >= 24, (row[0], n)
