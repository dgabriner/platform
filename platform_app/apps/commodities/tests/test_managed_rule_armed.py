"""P3.1: a commodity threshold that is already crossed when its core rule is created (new
commodity, threshold added, or series linked later) starts disarmed: no alert on the first
evaluation, an alert once the price clears and crosses again. Page flags are unaffected."""
from datetime import timedelta

from platform_app.apps.commodities.models.commodity import Commodity, rule_ref
from platform_app.apps.commodities.pricing import commodity_row_summary
from platform_app.core.alerts import evaluate_alerts
from platform_app.core.data.fake_seed import ensure_fake_series, fake_series_by_key
from platform_app.core.data.observations import latest_date, upsert_observations
from platform_app.core.models import AlertEvent, AlertRule
from platform_app.core.testing import make_row

def _wheat(price):
    """Seed fake wheat and set its latest price. The day comes from the seed's own last point, read
    per test: a module-level date.today() goes stale when a run crosses midnight, and the seed would
    then add a newer point that hides this price."""
    ensure_fake_series(commit=True)
    wheat = fake_series_by_key()["FAKE-WHEAT-DEMO"]
    day = latest_date(wheat.id)
    upsert_observations(wheat.id, [(day, price)], commit=True)
    return wheat, day


def _rule(db, c, kind):
    return db.session.execute(db.select(AlertRule).filter_by(managed_ref=rule_ref(c.id, kind))).scalar_one()


def _events(db):
    return db.session.execute(db.select(db.func.count(AlertEvent.id))).scalar()


def test_new_commodity_with_crossed_thresholds_does_not_burst(app, db):
    wheat, day = _wheat(9.0)
    c = make_row(Commodity, name="Wheat (test)", watching=True, series_id=wheat.id, alert_above=8.0,
                 alert_below=9.5, category="g", unit="u")
    assert _rule(db, c, "above").armed is False and _rule(db, c, "below").armed is False
    assert commodity_row_summary(c)["alert"] == "above"         # page flag unchanged
    assert evaluate_alerts()["fired"] == 0 and _events(db) == 0
    upsert_observations(wheat.id, [(day + timedelta(days=1), 7.5)], commit=True)   # clears above (below still holds)
    evaluate_alerts()
    upsert_observations(wheat.id, [(day + timedelta(days=2), 8.0)], commit=True)   # above again
    assert evaluate_alerts()["fired"] == 1 and _events(db) == 1


def test_threshold_added_or_series_linked_later_follows_the_same_rule(client, login, member, db, app):
    wheat, day = _wheat(9.0)
    c = make_row(Commodity, name="Wheat (test)", watching=True, alert_above=8.0, category="g", unit="u")
    assert db.session.execute(db.select(AlertRule)).first() is None      # no series: no rule yet
    login(member)
    client.post(f"/commodities/{c.id}/edit", data={"name": "Wheat (test)", "category": "g", "unit": "u",
                                                   "series_id": wheat.id, "alert_above": "8",
                                                   "alert_below": "3", "watching": "1"})
    assert _rule(db, c, "above").armed is False                           # crossed when linked
    assert _rule(db, c, "below").armed is True                            # not crossed
    assert evaluate_alerts()["fired"] == 0


def test_uncrossed_threshold_fires_on_first_cross(app, db):
    wheat, day = _wheat(7.0)
    c = make_row(Commodity, name="Wheat (test)", watching=True, series_id=wheat.id, alert_above=8.0,
                 category="g", unit="u")
    assert _rule(db, c, "above").armed is True
    upsert_observations(wheat.id, [(day + timedelta(days=1), 8.1)], commit=True)
    assert evaluate_alerts()["fired"] == 1


def test_editing_a_threshold_to_a_crossed_value_does_not_fire(client, login, member, db, app):
    """P3.2: the commodity edit path uses the same initial_armed logic as create."""
    wheat, day = _wheat(9.0)
    c = make_row(Commodity, name="Wheat (test)", watching=True, series_id=wheat.id, alert_above=12.0,
                 category="g", unit="u")
    assert _rule(db, c, "above").armed is True
    login(member)
    form = {"name": "Wheat (test)", "category": "g", "unit": "u", "series_id": wheat.id, "watching": "1"}
    client.post(f"/commodities/{c.id}/edit", data=dict(form, alert_above="8"))     # 9 >= 8 already
    db.session.expire_all()
    assert _rule(db, c, "above").armed is False
    assert evaluate_alerts()["fired"] == 0 and _events(db) == 0
    assert commodity_row_summary(db.session.get(Commodity, c.id))["alert"] == "above"   # flag still shows
    client.post(f"/commodities/{c.id}/edit", data=dict(form, alert_above="10"))    # not crossed: armed
    db.session.expire_all()
    assert _rule(db, c, "above").armed is True
    upsert_observations(wheat.id, [(day + timedelta(days=1), 10.5)], commit=True)
    assert evaluate_alerts()["fired"] == 1
