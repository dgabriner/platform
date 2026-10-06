"""Watchlist, alert rule and inbox pages (P3.0): roles, CRUD, managed rules, nav unread count."""
from platform_app.core.alerts import evaluate_alerts
from platform_app.core.models import AlertRule, Notification, Watchlist, WatchlistItem
from tests.alerts_helpers import make_rule, make_series


def test_pages_need_sign_in(client):
    for url in ("/watchlists/", "/alerts/", "/notifications/"):
        r = client.get(url)
        assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_viewer_reads_but_cannot_write(client, login, viewer, db):
    s = make_series()
    login(viewer)
    for url in ("/watchlists/", "/alerts/", "/notifications/"):
        assert client.get(url).status_code == 200
    html = client.get("/alerts/").data.decode()
    assert 'data-create-form="alert-rule"' not in html and "read-only" in html
    assert client.post("/watchlists/", data={"name": "Nope"}).status_code == 403
    assert client.post("/alerts/", data={"series_id": s.id, "kind": "above", "threshold": "1"}).status_code == 403
    assert db.session.execute(db.select(Watchlist)).first() is None


def test_member_watchlist_crud(client, login, member, db):
    s = make_series(points=[(0, 3.25)])
    login(member)
    r = client.post("/watchlists/", data={"name": "Rates", "description": "Things I follow"})
    assert r.status_code == 302
    wl = db.session.execute(db.select(Watchlist)).scalar_one()
    assert (wl.name, wl.created_by_id) == ("Rates", member.id)
    assert client.post("/watchlists/", data={"name": "Rates"}).status_code == 302   # duplicate: flash, no row
    assert db.session.execute(db.select(db.func.count(Watchlist.id))).scalar() == 1

    assert client.post(f"/watchlists/{wl.id}/items", data={"series_id": s.id, "note": "10y"}).status_code == 302
    assert client.post(f"/watchlists/{wl.id}/items", data={"series_id": 99999}).status_code == 302  # unknown series
    items = db.session.execute(db.select(WatchlistItem)).scalars().all()
    assert [(i.series_id, i.note) for i in items] == [(s.id, "10y")]
    html = client.get(f"/watchlists/{wl.id}").data.decode()
    assert 'data-row="watchlist-item"' in html and "3.25" in html

    assert client.post(f"/watchlists/{wl.id}/edit", data={"name": "Rates 2"}).status_code == 302
    assert db.session.get(Watchlist, wl.id).name == "Rates 2"
    r = client.post(f"/watchlists/{wl.id}/items/{items[0].id}/delete", headers={"HX-Request": "true"})
    assert r.status_code == 200 and db.session.execute(db.select(WatchlistItem)).first() is None
    assert client.post(f"/watchlists/{wl.id}/delete").status_code == 302
    assert db.session.execute(db.select(Watchlist)).first() is None


def test_member_rule_crud_and_toggle(client, login, member, db):
    s = make_series(points=[(0, 3.0)])
    login(member)
    r = client.post("/alerts/", data={"name": "Big move", "series_id": s.id, "kind": "pct_up",
                                      "threshold": "5", "window_days": "30"})
    assert r.status_code == 302
    rule = db.session.execute(db.select(AlertRule)).scalar_one()
    assert (rule.kind, rule.threshold, rule.window_days, rule.enabled) == ("pct_up", 5.0, 30, True)
    # invalid: percent rule without a window
    client.post("/alerts/", data={"series_id": s.id, "kind": "pct_down", "threshold": "5"})
    assert db.session.execute(db.select(db.func.count(AlertRule.id))).scalar() == 1
    html = client.get("/alerts/").data.decode()
    assert "up by at least 5% over 30 days" in html

    assert client.post(f"/alerts/{rule.id}/toggle").status_code == 302
    assert db.session.get(AlertRule, rule.id).enabled is False
    assert client.post(f"/alerts/{rule.id}/edit", data={"series_id": s.id, "kind": "below", "threshold": "2",
                                                         "enabled": "1"}).status_code == 302
    rule = db.session.get(AlertRule, rule.id)
    assert (rule.kind, rule.threshold, rule.window_days, rule.enabled) == ("below", 2.0, None, True)
    assert client.post(f"/alerts/{rule.id}/delete").status_code == 302
    assert db.session.execute(db.select(AlertRule)).first() is None


def test_managed_rules_are_read_only_on_core_pages_except_toggle(client, login, member, db):
    s = make_series(points=[(0, 3.0)])
    rule = make_rule(s, "above", 1, managed_by="someapp", managed_ref="x:1:above")
    login(member)
    html = client.get("/alerts/").data.decode()
    assert 'data-managed="someapp"' in html
    assert client.get(f"/alerts/{rule.id}/edit").status_code == 302
    client.post(f"/alerts/{rule.id}/edit", data={"series_id": s.id, "kind": "above", "threshold": "99"})
    client.post(f"/alerts/{rule.id}/delete")
    rule = db.session.get(AlertRule, rule.id)
    assert rule is not None and rule.threshold == 1
    client.post(f"/alerts/{rule.id}/toggle")
    assert db.session.get(AlertRule, rule.id).enabled is False


def test_inbox_unread_count_mark_read_and_mark_all(client, login, member, viewer, db):
    s = make_series(points=[(0, 11.0), (1, 12.0)])
    make_rule(s, "above", 10, name="Hot")
    make_rule(s, "above", 5, name="Warm")
    evaluate_alerts()
    login(member)
    html = client.get("/notifications/").data.decode()
    assert 'id="nav-unread" data-unread="2"' in html
    assert html.count('data-row="notification"') == 2 and "Alert: Hot" in html
    mine = db.session.execute(db.select(Notification).filter_by(user_id=member.id)
                              .order_by(Notification.id)).scalars().all()
    r = client.post(f"/notifications/{mine[0].id}/read", headers={"HX-Request": "true"})
    assert r.status_code == 200 and 'data-read="yes"' in r.data.decode()
    assert 'data-unread="1"' in client.get("/alerts/").data.decode()
    # the viewer's copies are theirs: the member cannot mark them
    theirs = db.session.execute(db.select(Notification).filter_by(user_id=viewer.id)).scalars().first()
    assert client.post(f"/notifications/{theirs.id}/read").status_code == 404
    assert client.post("/notifications/read-all").status_code == 302
    assert 'id="nav-unread"' not in client.get("/alerts/").data.decode()
    assert db.session.get(Notification, theirs.id).read_at is None
    unread_view = client.get("/notifications/?show=unread").data.decode()
    assert 'data-row="notification"' not in unread_view
