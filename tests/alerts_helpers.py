"""Helpers for watchlist and alert tests: series with hand-written observations (no network)."""
from datetime import date, timedelta

from platform_app.core.data import upsert_observations
from platform_app.core.extensions import db

D0 = date(2026, 9, 1)


def make_series(external_id="TEST-1", points=(), source="fake"):
    """A series with observations [(day_offset_or_date, value), ...] starting at D0."""
    from platform_app.core.models import Series
    s = Series(source=source, external_id=external_id, title=f"{external_id} (test)")
    db.session.add(s)
    db.session.commit()
    if points:
        add_points(s, points)
    return s


def add_points(series, points):
    rows = [(D0 + timedelta(days=d) if isinstance(d, int) else d, v) for d, v in points]
    upsert_observations(series.id, rows, commit=True)


def make_rule(series, kind="above", threshold=10.0, window_days=None, workspace=None, **kw):
    from platform_app.core.models import AlertRule
    from platform_app.core.workspaces import ensure_default_workspace
    ws = workspace or ensure_default_workspace()
    r = AlertRule(workspace_id=ws.id, series_id=series.id, kind=kind, threshold=threshold,
                  window_days=window_days, **kw)
    db.session.add(r)
    db.session.commit()
    return r


def events_of(rule):
    from platform_app.core.models import AlertEvent
    return db.session.execute(db.select(AlertEvent).filter_by(rule_id=rule.id)
                              .order_by(AlertEvent.observation_date)).scalars().all()
