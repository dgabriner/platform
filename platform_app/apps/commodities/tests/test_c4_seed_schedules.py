"""flask seed creates the catalog schedules paused and never touches the network, even with
CONNECTOR_ALLOW_NETWORK on (its default outside tests)."""
import urllib.request

import pytest

from platform_app.apps.commodities.sources import CATALOG
from platform_app.core.models import Job, Series, SeriesSchedule


@pytest.fixture()
def network_on_but_watched(app, monkeypatch):
    app.config["CONNECTOR_ALLOW_NETWORK"] = True
    app.extensions.pop("connector_transport", None)
    opened = []

    def refuse(*a, **k):
        opened.append(a)
        raise AssertionError("network call during seed")
    # urlopen and the connector transport's build_opener both end in OpenerDirector.open
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", refuse)
    return opened


def _catalog_schedules(db):
    keys = {(r[3], r[4]) for r in CATALOG}
    rows = db.session.execute(db.select(SeriesSchedule, Series).join(Series, Series.id == SeriesSchedule.series_id)).all()
    return [sched for sched, s in rows if (s.source, s.external_id) in keys]


def test_seed_leaves_catalog_schedules_disabled_and_offline(app, db, network_on_but_watched):
    from platform_app.apps.commodities import seed
    from platform_app.core.data.schedules import enqueue_due
    seed()
    db.session.commit()
    scheds = _catalog_schedules(db)
    assert len(scheds) == len({(r[3], r[4]) for r in CATALOG}) >= 16
    assert all(s.enabled is False and s.interval_seconds == 86400 for s in scheds)
    assert enqueue_due() == []                                   # nothing due: no refresh jobs
    assert db.session.execute(db.select(Job).filter_by(name="refresh_series")).first() is None
    assert network_on_but_watched == []


def test_reseed_keeps_a_schedule_the_operator_resumed(app, db, network_on_but_watched):
    from platform_app.apps.commodities import seed
    seed()
    db.session.commit()
    first = _catalog_schedules(db)[0]
    first.enabled = True
    db.session.commit()
    seed()
    db.session.commit()
    db.session.expire_all()
    assert db.session.get(SeriesSchedule, first.id).enabled is True
    assert sum(s.enabled for s in _catalog_schedules(db)) == 1
