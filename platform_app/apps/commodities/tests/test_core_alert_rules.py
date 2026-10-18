"""Commodities Tracker thresholds on core alert rules (P3.0).

alert_above / alert_below stay as columns (expand step) and each one with a linked series is
mirrored by a core rule managed by this app, on every write path. The page shows the same
flags as before P3.0; the flags now come from those rules."""

import pytest

from platform_app.apps.commodities.models.commodity import Commodity, rule_ref
from platform_app.apps.commodities.pricing import commodity_row_summary
from platform_app.core.alerts import evaluate_alerts
from platform_app.core.data.fake_seed import ensure_fake_series, fake_series_by_key
from platform_app.core.data.observations import latest_date, upsert_observations
from platform_app.core.models import AlertEvent, AlertRule
from platform_app.core.testing import make_row


def _rules(db):
    return {r.managed_ref: r for r in db.session.execute(db.select(AlertRule)).scalars()}


def _legacy_flag(c, latest):
    """The pre-P3.0 rule from pricing.py, kept here as the reference the page must match."""
    if latest is None:
        return None
    if c.alert_above is not None and latest >= c.alert_above:
        return "above"
    if c.alert_below is not None and latest <= c.alert_below:
        return "below"
    return None


@pytest.fixture()
def wheat(app, db):
    ensure_fake_series(commit=True)
    return fake_series_by_key()["FAKE-WHEAT-DEMO"]


def test_rules_follow_create_update_and_delete(app, db, wheat):
    c = make_row(Commodity, name="Wheat (test)", category="grains", unit="bu", series_id=wheat.id,
                 alert_above=8.0, alert_below=5.0)
    rules = _rules(db)
    assert set(rules) == {rule_ref(c.id, "above"), rule_ref(c.id, "below")}
    above = rules[rule_ref(c.id, "above")]
    assert (above.kind, above.threshold, above.series_id, above.workspace_id, above.managed_by) == (
        "above", 8.0, wheat.id, c.workspace_id, "commodities")

    c.alert_above, c.alert_below = 9.5, None
    db.session.commit()
    rules = _rules(db)
    assert set(rules) == {rule_ref(c.id, "above")} and rules[rule_ref(c.id, "above")].threshold == 9.5

    c.series_id = None                       # no series: no rule, threshold kept in the column
    db.session.commit()
    assert _rules(db) == {} and db.session.get(Commodity, c.id).alert_above == 9.5

    c.series_id = wheat.id
    db.session.commit()
    assert set(_rules(db)) == {rule_ref(c.id, "above")}
    db.session.delete(c)
    db.session.commit()
    assert _rules(db) == {}


def test_page_and_api_writes_sync_rules(client, login, member, admin_user, db, wheat, token_for):
    login(member)
    client.post("/commodities/", data={"name": "Paged (test)", "category": "g", "unit": "u",
                                       "series_id": wheat.id, "alert_above": "8", "watching": "1"})
    c = db.session.execute(db.select(Commodity)).scalar_one()
    assert set(_rules(db)) == {rule_ref(c.id, "above")}
    client.post(f"/commodities/{c.id}/edit", data={"name": "Paged (test)", "category": "g", "unit": "u",
                                                   "series_id": wheat.id, "alert_below": "4", "watching": "1"})
    assert set(_rules(db)) == {rule_ref(c.id, "below")}
    h = token_for(admin_user)
    r = client.patch(f"/api/v1/commodities/{c.id}", headers=h, json={"alert_above": 7.5})
    assert r.status_code == 200
    assert {k: v.threshold for k, v in _rules(db).items()} == {rule_ref(c.id, "above"): 7.5,
                                                               rule_ref(c.id, "below"): 4.0}
    assert client.post(f"/commodities/{c.id}/delete").status_code == 302
    assert _rules(db) == {}


@pytest.mark.parametrize("latest", [9.5, 8.0, 7.99, 6.0, 5.0, 4.0])
@pytest.mark.parametrize("above,below", [(8.0, 5.0), (8.0, None), (None, 5.0), (None, None), (4.0, 9.0)])
def test_flags_match_the_pre_p30_rule(app, db, wheat, latest, above, below):
    upsert_observations(wheat.id, [(latest_date(wheat.id), latest)], commit=True)
    c = make_row(Commodity, name="Flag (test)", watching=True, series_id=wheat.id, alert_above=above,
                 alert_below=below, category="grains", unit="bushel")
    row = commodity_row_summary(c)
    assert row["alert"] == _legacy_flag(c, latest)
    if row["alert"]:
        assert row["alert_threshold"] == (above if row["alert"] == "above" else below)


def test_home_page_shows_the_same_flags(client, login, viewer, db, wheat):
    from platform_app.apps.commodities import seed
    seed()
    db.session.commit()
    login(viewer)
    html = client.get("/commodities/").data.decode()
    rows = db.session.execute(db.select(Commodity).where(Commodity.watching.is_(True))).scalars().all()
    from platform_app.core.data.summary import latest_value
    for c in rows:
        flag = _legacy_flag(c, latest_value(c.series_id) if c.series_id else None)
        seg = html.split(f'data-row="commodity-summary" data-id="{c.id}"', 1)[1].split("</tr>", 1)[0]
        if flag == "above":
            assert f"<b>above {c.alert_above}</b>" in seg
        elif flag == "below":
            assert f"<b>below {c.alert_below}</b>" in seg
        else:
            assert '<span class="small">ok</span>' in seg
    assert "<b>above 8.0</b>" in html          # fake wheat sits above 8 at the end of its curve


def test_disabled_rule_hides_its_flag_and_evaluator_uses_rules(app, db, wheat, member):
    day = latest_date(wheat.id)                                         # the seed's last day, not the clock
    upsert_observations(wheat.id, [(day, 7.0)], commit=True)            # below: the new rule starts armed
    c = make_row(Commodity, name="Wheat (test)", watching=True, series_id=wheat.id, alert_above=8.0,
                 category="grains", unit="bushel")
    upsert_observations(wheat.id, [(day, 9.0)], commit=True)            # crosses after the rule exists
    assert evaluate_alerts()["fired"] == 1
    ev = db.session.execute(db.select(AlertEvent)).scalar_one()
    assert ev.rule.managed_ref == rule_ref(c.id, "above")
    rule = _rules(db)[rule_ref(c.id, "above")]
    rule.enabled = False
    db.session.commit()
    assert commodity_row_summary(c)["alert"] is None
    c.notes = "touch"                         # an unrelated edit keeps the user's enabled choice
    db.session.commit()
    assert _rules(db)[rule_ref(c.id, "above")].enabled is False


def test_rules_stay_in_the_commodity_workspace(app, db, wheat, make_workspace):
    other = make_workspace("other-ws")
    c = make_row(Commodity, workspace_id=other.id, name="Theirs (test)", series_id=wheat.id, alert_above=1.0,
                 category="g", unit="u")
    assert _rules(db)[rule_ref(c.id, "above")].workspace_id == other.id
