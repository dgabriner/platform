"""Alert rules and the evaluator (P3.0): each rule kind, dedupe per observation date, re-arm
after the condition clears, the job after a data refresh, and `flask alerts evaluate`."""
from datetime import timedelta

import pytest

from platform_app.core.alerts import condition_met, evaluate_alerts, validate_rule
from platform_app.core.jobs import run_pending
from platform_app.core.models import AlertRule, Job, Notification
from tests.alerts_helpers import D0, add_points, events_of, make_rule, make_series


# --- pure rule logic -------------------------------------------------------------------
@pytest.mark.parametrize("kind,threshold,value,base,expected", [
    ("above", 10, 10, None, True), ("above", 10, 9.99, None, False),
    ("below", 5, 5, None, True), ("below", 5, 5.01, None, False),
    ("pct_up", 5, 105, 100, True), ("pct_up", 5, 104.9, 100, False),
    ("pct_down", 5, 95, 100, True), ("pct_down", 5, 95.1, 100, False),
    ("pct_up", 5, 1, 0, None), ("pct_down", 5, 1, None, None),
    ("pct_up", 50, -5, -10, True),   # -10 -> -5 is +50% against |base|
])
def test_condition_met(kind, threshold, value, base, expected):
    assert condition_met(kind, threshold, value, base) is expected


def test_validate_rule():
    assert validate_rule("above", "3.5", None) == ("above", 3.5, None)
    assert validate_rule("below", 1, 30) == ("below", 1.0, None)          # window ignored
    assert validate_rule("pct_up", 5, "7") == ("pct_up", 5.0, 7)
    for bad in [("sideways", 1, None), ("pct_up", 5, None), ("pct_down", -5, 7), ("pct_up", 5, 0),
                ("above", None, None), ("above", float("nan"), None)]:
        with pytest.raises(ValueError):
            validate_rule(*bad)


# --- evaluator: each kind ----------------------------------------------------------------
def test_above_fires_and_records_event_and_notifications(app, db, member, viewer):
    s = make_series(points=[(0, 9.0), (1, 11.0)])
    rule = make_rule(s, "above", 10)
    out = evaluate_alerts()
    assert out["fired"] == 1
    [ev] = events_of(rule)
    assert (ev.observation_date, ev.value, ev.workspace_id) == (D0 + timedelta(days=1), 11.0, rule.workspace_id)
    notes = db.session.execute(db.select(Notification).order_by(Notification.user_id)).scalars().all()
    assert {n.user_id for n in notes} == {member.id, viewer.id}             # every member's inbox
    assert all(n.alert_event_id == ev.id and n.read_at is None for n in notes)
    assert "at or above 10" in notes[0].title and "11 on 2026-09-02" in notes[0].body
    assert db.session.get(AlertRule, rule.id).armed is False


def test_below_fires(app, db):
    s = make_series(points=[(0, 6.0), (1, 4.0)])
    rule = make_rule(s, "below", 5)
    assert evaluate_alerts()["fired"] == 1
    assert [e.value for e in events_of(rule)] == [4.0]


def test_pct_up_over_window(app, db):
    s = make_series(points=[(0, 100.0), (3, 103.0), (7, 106.0)])
    rule = make_rule(s, "pct_up", 5, window_days=7)
    assert evaluate_alerts()["fired"] == 1
    [ev] = events_of(rule)
    assert (ev.base_date, ev.base_value, round(ev.change_pct, 2)) == (D0, 100.0, 6.0)


def test_pct_up_uses_value_on_or_before_window_start(app, db):
    # window 5 days from day 7 is day 2: base is day 0's 100 (no point on day 2), not day 3's 103
    s = make_series(points=[(0, 100.0), (3, 103.0), (7, 105.5)])
    rule = make_rule(s, "pct_up", 5, window_days=5)
    evaluate_alerts()
    assert [e.base_value for e in events_of(rule)] == [100.0]


def test_pct_down_over_window_and_not_up(app, db):
    s = make_series(points=[(0, 100.0), (7, 90.0)])
    down = make_rule(s, "pct_down", 5, window_days=7)
    up = make_rule(s, "pct_up", 5, window_days=7)
    assert evaluate_alerts()["fired"] == 1
    assert [round(e.change_pct, 2) for e in events_of(down)] == [-10.0]
    assert events_of(up) == []


def test_pct_rule_without_base_does_nothing(app, db):
    s = make_series(points=[(5, 100.0), (7, 200.0)])
    rule = make_rule(s, "pct_up", 5, window_days=30)       # nothing 30 days before
    out = evaluate_alerts()
    assert out["no_data"] == 1 and out["fired"] == 0 and events_of(rule) == []


def test_series_without_observations_and_disabled_rules_are_skipped(app, db):
    empty = make_series("EMPTY")
    make_rule(empty, "above", 1)
    s = make_series(points=[(0, 50.0)])
    off = make_rule(s, "above", 1, enabled=False)
    out = evaluate_alerts()
    assert out["rules"] == 1 and out["no_data"] == 1 and events_of(off) == []


# --- dedupe and re-arm ------------------------------------------------------------------
def test_same_observation_date_never_fires_twice(app, db):
    s = make_series(points=[(0, 11.0)])
    rule = make_rule(s, "above", 10)
    assert evaluate_alerts()["fired"] == 1
    assert evaluate_alerts()["fired"] == 0            # disarmed: holds
    # even re-armed by hand, the same date is already recorded
    db.session.get(AlertRule, rule.id).armed = True
    db.session.commit()
    out = evaluate_alerts()
    assert out["fired"] == 0 and out["duplicates"] == 1
    assert len(events_of(rule)) == 1
    assert db.session.execute(db.select(db.func.count(Notification.id))).scalar() == 0  # nobody is a member


def test_still_met_on_a_new_date_does_not_fire_until_cleared(app, db):
    s = make_series(points=[(0, 11.0)])
    rule = make_rule(s, "above", 10)
    evaluate_alerts()
    add_points(s, [(1, 12.0)])                         # still above on the next date: no new event
    out = evaluate_alerts()
    assert out["held"] == 1 and out["fired"] == 0
    assert len(events_of(rule)) == 1


def test_rearms_after_condition_clears_then_fires_again(app, db):
    s = make_series(points=[(0, 11.0)])
    rule = make_rule(s, "above", 10)
    evaluate_alerts()
    add_points(s, [(1, 9.0)])                          # clears: re-arm
    out = evaluate_alerts()
    assert out["rearmed"] == 1 and db.session.get(AlertRule, rule.id).armed is True
    add_points(s, [(2, 10.5)])                         # met again: fires for the new date
    assert evaluate_alerts()["fired"] == 1
    assert [e.observation_date for e in events_of(rule)] == [D0, D0 + timedelta(days=2)]


def test_editing_a_rule_rearms_it(app, client, login, member, db):
    s = make_series(points=[(0, 11.0)])
    rule = make_rule(s, "above", 10)
    evaluate_alerts()
    login(member)
    r = client.post(f"/alerts/{rule.id}/edit", data={"series_id": s.id, "kind": "above", "threshold": "10.5",
                                                      "enabled": "1"})
    assert r.status_code == 302
    assert db.session.get(AlertRule, rule.id).armed is True


# --- job after refresh, CLI ----------------------------------------------------------------
def test_refresh_with_new_data_queues_evaluation_job(app, db):
    from platform_app.core.data.refresh import add_series, refresh_series
    from tests.data_helpers import offline_fred
    offline_fred(app)
    s, _, _ = add_series("fred", "DGS10", fetch_metadata=False)
    refresh_series(s, trigger="cli")                               # no rules: no job
    assert db.session.execute(db.select(Job).filter_by(name="evaluate_alerts")).first() is None
    rule = make_rule(s, "above", 0.0)
    from platform_app.core.models import Observation
    db.session.execute(db.delete(Observation).where(Observation.series_id == s.id))
    db.session.commit()
    refresh_series(s, trigger="cli")
    job = db.session.execute(db.select(Job).filter_by(name="evaluate_alerts")).scalar_one()
    assert job.payload["series_ids"] == [s.id]
    assert run_pending() >= 1
    assert db.session.get(Job, job.id).status == "done"
    assert len(events_of(rule)) == 1


def test_refresh_without_changes_queues_nothing(app, db):
    from platform_app.core.data.refresh import add_series, refresh_series
    from tests.data_helpers import offline_fred
    offline_fred(app)
    s, _, _ = add_series("fred", "DGS10", fetch_metadata=False)
    refresh_series(s, trigger="cli")
    make_rule(s, "above", 0.0)
    run = refresh_series(s, trigger="cli")                         # same values again
    assert run.status == "ok" and run.rows_upserted == 0
    assert db.session.execute(db.select(Job).filter_by(name="evaluate_alerts")).first() is None


def test_cli_evaluate(app, db):
    s = make_series(points=[(0, 11.0)])
    other = make_series("OTHER", points=[(0, 11.0)])
    rule = make_rule(s, "above", 10)
    rule2 = make_rule(other, "above", 10)
    runner = app.test_cli_runner()
    r = runner.invoke(args=["alerts", "evaluate", "--series-id", str(s.id)])
    assert r.exit_code == 0, r.output
    assert "Checked 1 rules: 1 fired" in r.output
    assert len(events_of(rule)) == 1 and events_of(rule2) == []
    r = runner.invoke(args=["alerts", "evaluate", "--enqueue"])
    assert r.exit_code == 0 and "Queued evaluate_alerts job" in r.output
    run_pending()
    assert len(events_of(rule2)) == 1


def test_seed_demo_fires_at_least_one_alert(app, db):
    app.config["DEV_OWNER_PASSWORD"] = "seed-test-password"
    r = app.test_cli_runner().invoke(args=["seed"])
    assert r.exit_code == 0, r.output
    from platform_app.core.models import AlertEvent, Observation, Series, User, Watchlist, WatchlistItem
    assert db.session.execute(db.select(db.func.count(AlertEvent.id))).scalar() >= 1
    assert db.session.execute(db.select(Watchlist)).scalars().all()
    owner = db.session.execute(db.select(User).filter_by(email=app.config["DEV_OWNER_EMAIL"])).scalar_one()
    assert db.session.execute(db.select(Notification).filter_by(user_id=owner.id)).first() is not None
    bls = db.session.execute(db.select(Series).filter_by(source="bls", external_id="CUUR0000SA0")).scalar_one()
    assert db.session.execute(db.select(db.func.count()).select_from(Observation).where(Observation.series_id == bls.id)).scalar() >= 1
    assert db.session.execute(db.select(WatchlistItem).filter_by(series_id=bls.id)).first() is not None
    r2 = app.test_cli_runner().invoke(args=["seed"])               # idempotent: nothing new fires
    assert r2.exit_code == 0 and "0 fired" in r2.output
    assert db.session.execute(db.select(db.func.count(Watchlist.id))).scalar() == 1
