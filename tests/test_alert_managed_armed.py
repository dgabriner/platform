"""P3.1: a managed rule created when its threshold is already crossed starts disarmed, so it
does not fire on the first evaluation; it fires after the value clears and crosses again."""
from datetime import timedelta

import pytest

from platform_app.core.alerts import evaluate_alerts
from platform_app.core.alerts.managed import initial_armed, sync_managed_rule
from platform_app.core.models import AlertRule
from platform_app.core.workspaces import ensure_default_workspace
from tests.alerts_helpers import D0, add_points, events_of, make_series


def _sync(db, series, kind, threshold, ref="someapp:1"):
    with db.engine.begin() as conn:
        sync_managed_rule(conn, managed_by="someapp", managed_ref=f"{ref}:{kind}",
                          workspace_id=ensure_default_workspace().id, series_id=series.id if series else None,
                          kind=kind, threshold=threshold, name="t")
    return db.session.execute(db.select(AlertRule).filter_by(managed_ref=f"{ref}:{kind}")).scalar_one()


@pytest.mark.parametrize("kind,threshold,armed", [
    ("above", 10, False), ("above", 12, True), ("below", 12, False), ("below", 10, True)])
def test_new_managed_rule_armed_from_latest_value(app, db, kind, threshold, armed):
    s = make_series(points=[(0, 20.0), (1, 11.0)])        # latest is 11
    assert _sync(db, s, kind, threshold).armed is armed


def test_initial_armed_without_data_or_base_is_armed(app, db):
    empty = make_series("EMPTY")
    s = make_series("S", points=[(5, 100.0)])
    with db.engine.connect() as conn:
        assert initial_armed(conn, empty.id, "above", 1.0) is True
        assert initial_armed(conn, s.id, "pct_up", 5.0, 30) is True     # no base 30 days back
        assert initial_armed(conn, s.id, "above", 50.0) is False


def test_initial_armed_for_percent_kinds(app, db):
    s = make_series(points=[(0, 100.0), (7, 110.0)])
    with db.engine.connect() as conn:
        assert initial_armed(conn, s.id, "pct_up", 5.0, 7) is False
        assert initial_armed(conn, s.id, "pct_down", 5.0, 7) is True


def test_already_crossed_rule_fires_only_after_clearing_and_crossing_again(app, db):
    s = make_series(points=[(0, 11.0)])
    rule = _sync(db, s, "above", 10)
    out = evaluate_alerts()
    assert (out["fired"], out["held"]) == (0, 1) and events_of(rule) == []    # no first-evaluation burst
    add_points(s, [(1, 9.0)])
    assert evaluate_alerts()["rearmed"] == 1
    add_points(s, [(2, 10.5)])
    assert evaluate_alerts()["fired"] == 1
    assert [e.observation_date for e in events_of(rule)] == [D0 + timedelta(days=2)]


def test_not_crossed_rule_fires_on_first_cross(app, db):
    s = make_series(points=[(0, 9.0)])
    rule = _sync(db, s, "above", 10)
    assert rule.armed is True
    add_points(s, [(1, 10.0)])
    assert evaluate_alerts()["fired"] == 1 and len(events_of(rule)) == 1
