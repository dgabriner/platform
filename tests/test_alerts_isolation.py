"""Workspace isolation for watchlists, alert rules, events and notifications (P3.0): no page
or API call reaches another workspace's rows; the evaluator only notifies the rule's
workspace."""
import pytest

from platform_app.core.alerts import evaluate_alerts
from platform_app.core.auth.tokens import issue_token
from platform_app.core.models import AlertEvent, AlertRule, Notification, Watchlist, WatchlistItem
from tests.alerts_helpers import make_rule, make_series

ALL_SCOPES = ["watchlists:read", "watchlists:write", "alerts:read", "alerts:write",
              "notifications:read", "notifications:write"]


@pytest.fixture()
def two_workspaces(db, make_workspace, make_user):
    """Workspace A (default) and B, each with an admin, a watchlist, a rule that fired and a
    notification. Returns a dict of everything."""
    from platform_app.core.workspaces import ensure_default_workspace
    a = ensure_default_workspace()
    b = make_workspace("ws-b")
    ua = make_user("a@test.local", "admin", workspace=a)
    ub = make_user("b@test.local", "admin", workspace=b)
    s = make_series(points=[(0, 11.0)])
    out = {"a": a, "b": b, "ua": ua, "ub": ub, "series": s}
    for key, ws in (("a", a), ("b", b)):
        wl = Watchlist(workspace_id=ws.id, name=f"List {key}")
        db.session.add(wl)
        db.session.flush()
        it = WatchlistItem(workspace_id=ws.id, watchlist_id=wl.id, series_id=s.id)
        db.session.add(it)
        db.session.commit()
        out[f"wl_{key}"], out[f"item_{key}"] = wl, it
        out[f"rule_{key}"] = make_rule(s, "above", 10, workspace=ws, name=f"Rule {key}")
    evaluate_alerts()
    for key in ("a", "b"):
        out[f"note_{key}"] = db.session.execute(db.select(Notification).filter_by(
            workspace_id=out[key].id)).scalar_one()
        out[f"event_{key}"] = db.session.execute(db.select(AlertEvent).filter_by(
            workspace_id=out[key].id)).scalar_one()
    return out


def test_evaluator_notifies_only_the_rules_workspace(two_workspaces):
    w = two_workspaces
    assert w["note_a"].user_id == w["ua"].id and w["note_b"].user_id == w["ub"].id
    assert w["event_a"].rule_id == w["rule_a"].id and w["event_b"].rule_id == w["rule_b"].id


def test_pages_do_not_cross_workspaces(client, login, two_workspaces, db):
    w = two_workspaces
    login(w["ua"])
    html = client.get("/watchlists/").data.decode()
    assert "List a" in html and "List b" not in html
    html = client.get("/alerts/").data.decode()
    assert "Rule a" in html and "Rule b" not in html
    assert html.count('data-row="alert-event"') == 1
    html = client.get("/notifications/").data.decode()
    assert html.count('data-row="notification"') == 1 and f'data-id="{w["note_a"].id}"' in html
    b_wl, b_rule, b_item = w["wl_b"].id, w["rule_b"].id, w["item_b"].id
    for method, url in [
        ("get", f"/watchlists/{b_wl}"), ("get", f"/watchlists/{b_wl}/edit"),
        ("post", f"/watchlists/{b_wl}/edit"), ("post", f"/watchlists/{b_wl}/delete"),
        ("post", f"/watchlists/{b_wl}/items"), ("post", f"/watchlists/{b_wl}/items/{b_item}/delete"),
        ("post", f"/watchlists/{w['wl_a'].id}/items/{b_item}/delete"),
        ("get", f"/alerts/{b_rule}/edit"), ("post", f"/alerts/{b_rule}/edit"),
        ("post", f"/alerts/{b_rule}/toggle"), ("post", f"/alerts/{b_rule}/delete"),
        ("post", f"/notifications/{w['note_b'].id}/read"),
    ]:
        r = getattr(client, method)(url, data={"name": "x", "series_id": w["series"].id, "kind": "above",
                                               "threshold": "1"})
        assert r.status_code == 404, (method, url, r.status_code)
    client.post("/notifications/read-all")
    db.session.expire_all()
    assert db.session.get(Notification, w["note_b"].id).read_at is None
    assert db.session.get(AlertRule, b_rule).enabled is True
    assert db.session.get(Watchlist, b_wl).name == "List b"


def test_member_of_both_sees_each_workspace_separately(client, login, two_workspaces, db):
    from platform_app.core.workspaces import set_membership
    w = two_workspaces
    set_membership(w["ua"], w["b"], "viewer")
    db.session.commit()
    login(w["ua"])
    assert "List b" not in client.get("/watchlists/").data.decode()
    html = client.get("/watchlists/", headers={"X-Workspace": "ws-b"}).data.decode()
    assert "List b" in html and "List a" not in html
    assert client.post(f"/alerts/{w['rule_b'].id}/toggle", headers={"X-Workspace": "ws-b"}).status_code == 403


def _token(db, user, ws, scopes=ALL_SCOPES):
    _, plaintext = issue_token(scopes=scopes, user=user, workspace=ws)
    db.session.commit()
    return {"Authorization": f"Bearer {plaintext}"}


def test_api_does_not_cross_workspaces(client, two_workspaces, db):
    w = two_workspaces
    h = _token(db, w["ua"], w["a"])
    assert [x["name"] for x in client.get("/api/v1/watchlists", headers=h).json] == ["List a"]
    assert [x["name"] for x in client.get("/api/v1/alert-rules", headers=h).json] == ["Rule a"]
    assert [x["rule_id"] for x in client.get("/api/v1/alert-events", headers=h).json] == [w["rule_a"].id]
    assert [x["id"] for x in client.get("/api/v1/notifications", headers=h).json] == [w["note_a"].id]
    b_wl, b_rule = w["wl_b"].id, w["rule_b"].id
    for method, url, body in [
        ("get", f"/api/v1/watchlists/{b_wl}", None), ("patch", f"/api/v1/watchlists/{b_wl}", {"name": "x"}),
        ("delete", f"/api/v1/watchlists/{b_wl}", None),
        ("post", f"/api/v1/watchlists/{b_wl}/items", {"series_id": w["series"].id}),
        ("delete", f"/api/v1/watchlists/{b_wl}/items/{w['series'].id}", None),
        ("get", f"/api/v1/alert-rules/{b_rule}", None), ("patch", f"/api/v1/alert-rules/{b_rule}", {"enabled": False}),
        ("delete", f"/api/v1/alert-rules/{b_rule}", None),
        ("post", f"/api/v1/notifications/{w['note_b'].id}/read", None),
    ]:
        r = getattr(client, method)(url, headers=h, json=body)
        assert r.status_code == 404, (method, url, r.status_code)
    # filtering by another workspace's rule id finds nothing
    assert client.get("/api/v1/alert-events", headers=h, query_string={"rule_id": b_rule}).json == []
    # a token pinned to A cannot switch to B with the header
    assert client.get("/api/v1/watchlists", headers={**h, "X-Workspace": "ws-b"}).status_code == 403
    assert client.post("/api/v1/notifications/read-all", headers=h).json == {"marked": 1}
    db.session.expire_all()
    assert db.session.get(Notification, w["note_b"].id).read_at is None
    assert db.session.get(AlertRule, b_rule).enabled is True


def test_watchlist_item_cannot_point_at_another_workspaces_watchlist(two_workspaces, db):
    w = two_workspaces
    db.session.add(WatchlistItem(workspace_id=w["a"].id, watchlist_id=w["wl_b"].id, series_id=w["series"].id))
    with pytest.raises(ValueError, match="in workspace"):
        db.session.flush()
    db.session.rollback()
