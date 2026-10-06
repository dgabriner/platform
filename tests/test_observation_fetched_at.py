"""observations.fetched_at: connectors stamp every value they fetch (unchanged ones too),
hand-written values carry no stamp, and the API returns it on request. Offline."""
from datetime import date, datetime, timedelta

from platform_app.core.data.observations import upsert_observations
from platform_app.core.data.refresh import add_series, refresh_series
from platform_app.core.models import Observation, Series
from platform_app.core.utils import utcnow
from tests.data_helpers import offline_fred

T1 = datetime(2026, 10, 1, 12, 0, 0)
T2 = datetime(2026, 10, 2, 12, 0, 0)
A, B = date(2026, 9, 28), date(2026, 9, 29)


def _series(db):
    s = Series(source="fred", external_id="FETCHED-T", title="t")
    db.session.add(s)
    db.session.commit()
    return s


def _stamps(db, s):
    db.session.expire_all()
    return {o.date: o.fetched_at for o in db.session.execute(
        db.select(Observation).filter_by(series_id=s.id)).scalars()}


def test_fetched_values_are_stamped_and_restamped_when_confirmed(app, db):
    s = _series(db)
    assert upsert_observations(s.id, [(A, 1.0), (B, 2.0)], fetched_at=T1) == 2
    assert _stamps(db, s) == {A: T1, B: T1}
    # same values fetched again later: nothing "changes", but the stamp moves forward
    assert upsert_observations(s.id, [(A, 1.0), (B, 2.0)], fetched_at=T2) == 0
    assert _stamps(db, s) == {A: T2, B: T2}
    # a revised value is stamped too
    assert upsert_observations(s.id, [(A, 1.5)], fetched_at=T2 + timedelta(hours=1)) == 1
    assert _stamps(db, s)[A] == T2 + timedelta(hours=1)
    # an older fetch (late worker) never moves a stamp backwards
    upsert_observations(s.id, [(B, 2.0)], fetched_at=T1)
    assert _stamps(db, s)[B] == T2


def test_hand_written_values_have_no_stamp(app, db):
    s = _series(db)
    upsert_observations(s.id, [(A, 1.0)])
    assert _stamps(db, s) == {A: None}
    upsert_observations(s.id, [(B, 2.0)], fetched_at=T1)
    upsert_observations(s.id, [(B, 2.0)])                  # same value by hand: stamp kept
    assert _stamps(db, s)[B] == T1
    upsert_observations(s.id, [(B, 3.0)])                  # overwritten by hand: no longer fetched
    assert _stamps(db, s)[B] is None


def test_refresh_stamps_every_fetched_observation(app, db):
    offline_fred(app)
    s, _, _ = add_series("fred", "DGS10")
    before = utcnow()
    run = refresh_series(s)
    assert run.status == "ok" and run.rows_fetched == 5
    stamps = set(_stamps(db, s).values())
    assert len(stamps) == 1
    stamp = stamps.pop()
    assert before <= stamp <= run.finished_at and s.last_fetched == stamp
    run2 = refresh_series(s)                               # values unchanged, stamp refreshed
    assert run2.rows_upserted == 0
    assert all(v > stamp for v in _stamps(db, s).values())


def test_api_returns_fetched_at_on_request(client, login, viewer, app, db):
    s = _series(db)
    upsert_observations(s.id, [(A, 1.0)], fetched_at=T1)
    upsert_observations(s.id, [(B, 2.0)])
    login(viewer)
    url = f"/api/v1/series/{s.id}/observations"
    assert all("fetched_at" not in o for o in client.get(url).json["observations"])
    obs = client.get(url, query_string={"fetched_at": "true"}).json["observations"]
    assert [(o["date"], o["fetched_at"]) for o in obs] == [("2026-09-28", "2026-10-01T12:00:00"),
                                                           ("2026-09-29", None)]
