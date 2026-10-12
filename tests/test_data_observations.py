"""series / observations tables and the idempotent upsert (runs on SQLite and Postgres)."""
from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError

from platform_app.core.data import delete_series, latest_date, normalize_points, upsert_observations
from platform_app.core.models import Observation, Series, SeriesSchedule


@pytest.fixture()
def series(db):
    s = Series(source="fred", external_id="DGS10", title="10-Year Treasury", units="Percent",
               frequency="Daily", meta={"seasonal_adjustment": "NSA"})
    db.session.add(s)
    db.session.commit()
    return s


def _values(db, series):
    return [(o.date, o.value) for o in db.session.execute(
        db.select(Observation).filter_by(series_id=series.id).order_by(Observation.date)).scalars()]


def test_series_unique_per_source_and_external_id(db, series):
    db.session.add(Series(source="fred", external_id="DGS10"))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()
    db.session.add(Series(source="other", external_id="DGS10"))
    db.session.commit()
    assert series.key == "fred:DGS10"
    assert db.session.get(Series, series.id).meta == {"seasonal_adjustment": "NSA"}


def test_upsert_inserts_then_is_idempotent(db, series):
    pts = [("2026-10-01", 4.1), ("2026-10-02", 4.2), (date(2026, 10, 3), 4.3)]
    assert upsert_observations(series.id, pts) == 3
    assert upsert_observations(series.id, pts) == 0  # same data: nothing changes
    assert _values(db, series) == [(date(2026, 10, 1), 4.1), (date(2026, 10, 2), 4.2), (date(2026, 10, 3), 4.3)]
    assert db.session.execute(db.select(db.func.count(Observation.id))).scalar() == 3


def test_upsert_updates_changed_values_only(db, series):
    upsert_observations(series.id, [("2026-10-01", 4.1), ("2026-10-02", 4.2)])
    changed = upsert_observations(series.id, [("2026-10-01", 4.1), ("2026-10-02", 4.25), ("2026-10-03", 4.3)])
    assert changed == 2  # one revision + one new date
    db.session.expire_all()
    assert _values(db, series)[1] == (date(2026, 10, 2), 4.25)
    assert latest_date(series.id) == date(2026, 10, 3)


def test_upsert_handles_many_rows_in_chunks(db, series):
    from datetime import timedelta
    start = date(2000, 1, 1)
    pts = [(start + timedelta(days=i), float(i)) for i in range(1234)]
    assert upsert_observations(series.id, pts) == 1234
    assert upsert_observations(series.id, pts) == 0
    assert latest_date(series.id) == start + timedelta(days=1233)


def test_normalize_skips_non_finite_and_keeps_the_good_row():
    rows = normalize_points([
        ("2020-01-01", "nan"), ("2020-01-02", "inf"), ("2020-01-03", "1e400"),
        ("2020-01-04", 1.25), ("2020-01-05", "1e-400"),
    ])
    assert rows == [{"date": date(2020, 1, 4), "value": 1.25}, {"date": date(2020, 1, 5), "value": 0.0}]
    assert all(isinstance(r["value"], float) for r in rows)


def test_normalize_drops_missing_and_keeps_last_duplicate():
    rows = normalize_points([("2026-01-02", None), {"date": "2026-01-01", "value": "1.5"},
                             ("2026-01-01", 2), ("2026-01-03T00:00:00", 3)])
    assert rows == [{"date": date(2026, 1, 1), "value": 2.0}, {"date": date(2026, 1, 3), "value": 3.0}]
    assert upsert_observations(1, []) == 0


def test_deleting_series_cascades(db, series):
    upsert_observations(series.id, [("2026-10-01", 1.0)])
    db.session.add(SeriesSchedule(series=series, interval_seconds=3600))
    db.session.commit()
    assert delete_series(series) == 1
    assert db.session.execute(db.select(db.func.count(Observation.id))).scalar() == 0
    assert db.session.execute(db.select(db.func.count(SeriesSchedule.id))).scalar() == 0
