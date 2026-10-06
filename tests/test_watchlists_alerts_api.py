"""/api/v1/watchlists, /api/v1/alert-rules, /api/v1/alert-events, /api/v1/notifications:
roles and token scopes (P3.0)."""
import pytest

from platform_app.core.alerts import evaluate_alerts
from platform_app.core.auth.tokens import issue_token
from platform_app.core.models import AlertRule, Watchlist
from platform_app.core.workspaces import ensure_default_workspace
from tests.alerts_helpers import make_rule, make_series


def _user_token(db, user, scopes):
    _, plaintext = issue_token(scopes=scopes, user=user, workspace=ensure_default_workspace())
    db.session.commit()
    return {"Authorization": f"Bearer {plaintext}"}


def test_scopes_are_declared(app):
    from platform_app.core.scopes import enabled_scopes
    assert {"watchlists:read", "watchlists:write", "alerts:read", "alerts:write", "notifications:read",
            "notifications:write"} <= set(enabled_scopes())


def test_anonymous_is_refused(client):
    for url in ("/api/v1/watchlists", "/api/v1/alert-rules", "/api/v1/alert-events", "/api/v1/notifications"):
        assert client.get(url).status_code == 401


def test_watchlist_api_crud_with_scopes(client, member, admin_user, db):
    s = make_series()
    h = _user_token(db, member, ["watchlists:read", "watchlists:write"])
    r = client.post("/api/v1/watchlists", headers=h, json={"name": "Energy", "description": "oil"})
    assert r.status_code == 201, r.json
    wid = r.json["id"]
    assert client.post("/api/v1/watchlists", headers=h, json={"name": "Energy"}).status_code == 409
    r = client.post(f"/api/v1/watchlists/{wid}/items", headers=h, json={"series_id": s.id, "note": "WTI"})
    assert r.status_code == 201 and r.json["series_key"] == s.key
    assert client.post(f"/api/v1/watchlists/{wid}/items", headers=h, json={"series_id": s.id}).status_code == 409
    assert client.post(f"/api/v1/watchlists/{wid}/items", headers=h, json={"series_id": 9999}).status_code == 422
    d = client.get(f"/api/v1/watchlists/{wid}", headers=h).json
    assert d["item_count"] == 1 and d["items"][0]["note"] == "WTI"
    assert client.patch(f"/api/v1/watchlists/{wid}", headers=h, json={"name": "Oil"}).json["name"] == "Oil"
    assert client.delete(f"/api/v1/watchlists/{wid}/items/{s.id}", headers=h).status_code == 204
    assert client.delete(f"/api/v1/watchlists/{wid}", headers=h).status_code == 403     # delete needs admin
    ha = _user_token(db, admin_user, ["watchlists:write"])
    assert client.delete(f"/api/v1/watchlists/{wid}", headers=ha).status_code == 204
    assert db.session.execute(db.select(Watchlist)).first() is None


def test_scope_and_role_checks(client, viewer, member, db, scoped_token):
    s = make_series()
    read_only = _user_token(db, member, ["watchlists:read", "alerts:read"])
    assert client.post("/api/v1/watchlists", headers=read_only, json={"name": "x"}).status_code == 403
    assert client.post("/api/v1/alert-rules", headers=read_only,
                       json={"series_id": s.id, "kind": "above", "threshold": 1}).status_code == 403
    assert client.get("/api/v1/notifications", headers=read_only).status_code == 403  # no notifications scope
    hv = _user_token(db, viewer, ["watchlists:write", "alerts:write"])                 # viewer role caps it
    assert client.post("/api/v1/watchlists", headers=hv, json={"name": "x"}).status_code == 403
    bot = scoped_token(["alerts:read", "alerts:write", "notifications:read"], ceiling="member")
    r = client.post("/api/v1/alert-rules", headers=bot, json={"series_id": s.id, "kind": "below", "threshold": 2})
    assert r.status_code == 201 and r.json["condition"] == "at or below 2"
    assert client.get("/api/v1/notifications", headers=bot).status_code == 403            # bots have no inbox


def test_alert_rule_api_crud_validation_and_events(client, member, admin_user, db):
    s = make_series(points=[(0, 100.0), (7, 110.0)])
    h = _user_token(db, member, ["alerts:read", "alerts:write"])
    bad = [{"series_id": s.id, "kind": "pct_up", "threshold": 5},                 # no window
           {"series_id": s.id, "kind": "pct_down", "threshold": -5, "window_days": 7},
           {"series_id": 9999, "kind": "above", "threshold": 1},
           {"series_id": s.id, "kind": "sideways", "threshold": 1}]
    for body in bad:
        assert client.post("/api/v1/alert-rules", headers=h, json=body).status_code == 422, body
    r = client.post("/api/v1/alert-rules", headers=h, json={"name": "Up 5", "series_id": s.id, "kind": "pct_up",
                                                            "threshold": 5, "window_days": 7})
    assert r.status_code == 201 and r.json["enabled"] is True and r.json["armed"] is True
    rid = r.json["id"]
    evaluate_alerts()
    ev = client.get("/api/v1/alert-events", headers=h).json
    assert [(e["rule_id"], e["observation_date"], round(e["change_pct"], 2)) for e in ev] == [
        (rid, "2026-09-08", 10.0)]
    assert client.get(f"/api/v1/alert-rules/{rid}", headers=h).json["armed"] is False
    r = client.patch(f"/api/v1/alert-rules/{rid}", headers=h, json={"threshold": 20})
    assert r.status_code == 200 and r.json["threshold"] == 20 and r.json["armed"] is True
    assert client.patch(f"/api/v1/alert-rules/{rid}", headers=h, json={"kind": "pct_down"}).json["window_days"] == 7
    assert client.patch(f"/api/v1/alert-rules/{rid}", headers=h, json={"enabled": False}).json["enabled"] is False
    assert [x["id"] for x in client.get("/api/v1/alert-rules", headers=h,
                                        query_string={"enabled": "false"}).json] == [rid]
    assert client.delete(f"/api/v1/alert-rules/{rid}", headers=h).status_code == 403    # admin only
    ha = _user_token(db, admin_user, ["alerts:write"])
    assert client.delete(f"/api/v1/alert-rules/{rid}", headers=ha).status_code == 204
    assert client.get("/api/v1/alert-events", headers=h).json == []                    # history goes with it


def test_managed_rule_api_allows_only_enabled(client, admin_user, db):
    s = make_series()
    rule = make_rule(s, "above", 1, managed_by="someapp", managed_ref="x:1:above")
    h = _user_token(db, admin_user, ["alerts:read", "alerts:write"])
    assert client.get(f"/api/v1/alert-rules/{rule.id}", headers=h).json["managed_by"] == "someapp"
    assert client.patch(f"/api/v1/alert-rules/{rule.id}", headers=h, json={"threshold": 5}).status_code == 409
    assert client.delete(f"/api/v1/alert-rules/{rule.id}", headers=h).status_code == 409
    assert client.patch(f"/api/v1/alert-rules/{rule.id}", headers=h, json={"enabled": False}).status_code == 200
    assert db.session.get(AlertRule, rule.id).enabled is False


@pytest.mark.parametrize("unread_only", [False, True])
def test_notifications_api(client, member, db, unread_only):
    s = make_series(points=[(0, 11.0)])
    make_rule(s, "above", 10, name="One")
    make_rule(s, "above", 5, name="Two")
    evaluate_alerts()
    h = _user_token(db, member, ["notifications:read", "notifications:write"])
    assert client.get("/api/v1/notifications/unread-count", headers=h).json == {"unread": 2}
    rows = client.get("/api/v1/notifications", headers=h).json
    assert len(rows) == 2 and all(not n["read"] for n in rows)
    r = client.post(f"/api/v1/notifications/{rows[0]['id']}/read", headers=h)
    assert r.status_code == 200 and r.json["read"] is True
    assert client.post(f"/api/v1/notifications/{rows[0]['id']}/read", headers=h).status_code == 200  # idempotent
    listed = client.get("/api/v1/notifications", headers=h, query_string={"unread": str(unread_only).lower()}).json
    assert len(listed) == (1 if unread_only else 2)
    assert client.post("/api/v1/notifications/read-all", headers=h).json == {"marked": 1}
    assert client.get("/api/v1/notifications/unread-count", headers=h).json == {"unread": 0}
