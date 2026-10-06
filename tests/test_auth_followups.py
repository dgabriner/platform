"""P1.11 auth follow-ups: scoped password tokens, legacy hdb_ sunset, membership revoked, invites."""
import logging
from datetime import timedelta

import pytest

from platform_app.core.auth.tokens import LEGACY_TOKEN_REMOVAL, issue_token
from platform_app.core.models import ApiToken, Membership, Workspace
from platform_app.core.observability import JsonFormatter
from platform_app.core.utils import utcnow
from platform_app.core.workspaces import set_membership

G = "/api/v1/greetings"


@pytest.fixture()
def default_ws(app, db):
    return db.session.execute(db.select(Workspace).filter_by(slug="default")).scalar_one()


def test_password_token_is_scoped_pinned_and_expires(client, db, member, default_ws):
    r = client.post("/api/v1/auth/token", json={"email": member.email, "password": "password123"})
    assert r.status_code == 201
    body = r.json
    assert body["token"].startswith("hdbt_")
    assert body["token_type"] == "Bearer"
    assert body["workspace"] == "default"
    assert body["scopes"] == ["*:*"]  # member default
    assert body["expires_at"]
    tok = ApiToken.find(body["token"])
    assert tok is not None and tok.user_id == member.id and tok.workspace_id == default_ws.id
    assert tok.expires_at is not None and tok.expires_at > utcnow()
    assert tok.expires_at <= utcnow() + timedelta(days=31)
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {body['token']}"})
    assert me.status_code == 200
    assert me.json["token"]["scopes"] == ["*:*"]
    assert me.json["workspace"] == "default"


def test_password_token_viewer_default_and_scope_cap(client, viewer, make_workspace, db, owner):
    r = client.post("/api/v1/auth/token", json={"email": viewer.email, "password": "password123"})
    assert r.status_code == 201 and r.json["scopes"] == ["*:read"]
    r = client.post("/api/v1/auth/token", json={
        "email": viewer.email, "password": "password123", "scopes": ["greetings:write", "products:read"]})
    assert r.status_code == 201
    assert r.json["scopes"] == ["greetings:read", "products:read"]  # write capped to read for viewer
    other = make_workspace("other-ws")
    set_membership(owner, other, "owner")
    set_membership(viewer, other, "viewer")
    db.session.commit()
    r = client.post("/api/v1/auth/token", json={
        "email": viewer.email, "password": "password123", "workspace": "other-ws", "expires": "2d",
        "scopes": ["greetings:read"]})
    assert r.status_code == 201 and r.json["workspace"] == "other-ws"
    assert r.json["scopes"] == ["greetings:read"]
    assert client.post("/api/v1/auth/token", json={
        "email": viewer.email, "password": "password123", "expires": "never"}).status_code == 400
    assert client.post("/api/v1/auth/token", json={
        "email": viewer.email, "password": "password123", "workspace": "nope"}).status_code == 403


def test_password_token_rate_limits_failed_attempts(client, member, monkeypatch):
    from platform_app.core.auth import rate_limit as pw_limit
    pw_limit.reset_password_failures()
    monkeypatch.setattr(pw_limit, "FAIL_LIMIT", 3)
    monkeypatch.setattr(pw_limit, "FAIL_WINDOW_SECONDS", 60.0)
    for _ in range(3):
        r = client.post("/api/v1/auth/token", json={"email": member.email, "password": "wrong"})
        assert r.status_code == 401
    r = client.post("/api/v1/auth/token", json={"email": member.email, "password": "wrong"})
    assert r.status_code == 429
    r = client.post("/api/v1/auth/token", json={"email": member.email, "password": "password123"})
    assert r.status_code == 429  # still locked
    # unlock by clearing (simulates window expiry)
    pw_limit.reset_password_failures()
    r = client.post("/api/v1/auth/token", json={"email": member.email, "password": "password123"})
    assert r.status_code == 201


def test_password_rate_limit_per_ip_across_emails(client, member, make_user, monkeypatch):
    from platform_app.core.auth import rate_limit as pw_limit
    pw_limit.reset_password_failures()
    monkeypatch.setattr(pw_limit, "FAIL_LIMIT", 100)  # email bucket will not trip first
    monkeypatch.setattr(pw_limit, "FAIL_IP_LIMIT", 4)
    monkeypatch.setattr(pw_limit, "FAIL_WINDOW_SECONDS", 60.0)
    other = make_user("other-fail@test.local", "member")
    # spray across emails from the same IP
    for email in (member.email, other.email, "ghost1@test.local", "ghost2@test.local"):
        r = client.post("/api/v1/auth/token", json={"email": email, "password": "wrong"})
        assert r.status_code == 401, email
    r = client.post("/api/v1/auth/token", json={"email": member.email, "password": "wrong"})
    assert r.status_code == 429
    # login form shares the same limiter
    r = client.post("/login", data={"email": member.email, "password": "wrong"})
    assert r.status_code == 429
    assert b"Too many failed" in r.data


def test_login_form_rate_limits_failed_attempts(client, member, monkeypatch):
    from platform_app.core.auth import rate_limit as pw_limit
    pw_limit.reset_password_failures()
    monkeypatch.setattr(pw_limit, "FAIL_LIMIT", 3)
    monkeypatch.setattr(pw_limit, "FAIL_WINDOW_SECONDS", 60.0)
    for _ in range(3):
        assert client.post("/login", data={"email": member.email, "password": "wrong"}).status_code == 401
    assert client.post("/login", data={"email": member.email, "password": "wrong"}).status_code == 429
    assert client.post("/login", data={"email": member.email, "password": "password123"}).status_code == 429
    pw_limit.reset_password_failures()
    assert client.post("/login", data={"email": member.email, "password": "password123"}).status_code == 302


def test_password_rate_limit_prunes_old_entries(monkeypatch):
    from platform_app.core.auth import rate_limit as pw_limit
    import time
    pw_limit.reset_password_failures()
    monkeypatch.setattr(pw_limit, "FAIL_WINDOW_SECONDS", 0.05)
    pw_limit.record_password_failure("a@test.local", "1.2.3.4")
    assert pw_limit._FAIL_ATTEMPTS  # noqa: SLF001
    time.sleep(0.06)
    assert not pw_limit.is_password_rate_limited("a@test.local", "1.2.3.4")
    # prune removed the stale keys
    assert pw_limit._FAIL_ATTEMPTS == {}  # noqa: SLF001


def test_legacy_hdb_token_logs_deprecation_warning(client, member, token_for, caplog):
    assert LEGACY_TOKEN_REMOVAL == "2026-12-31"
    h = token_for(member)  # issues hdb_
    with caplog.at_level(logging.WARNING, logger="platform.auth.tokens"):
        r = client.get("/api/v1/auth/me", headers=h)
    assert r.status_code == 200 and r.json["token"] is None
    assert any("deprecated legacy hdb_" in rec.getMessage() and LEGACY_TOKEN_REMOVAL in rec.getMessage()
               for rec in caplog.records)


def test_membership_revoked_token_gets_401_everywhere(client, db, member, default_ws):
    tok, plaintext = issue_token(scopes=["*:read"], user=member, workspace=default_ws, expires="30d")
    db.session.commit()
    h = {"Authorization": f"Bearer {plaintext}"}
    assert client.get("/api/v1/auth/me", headers=h).status_code == 200
    assert client.get(G, headers=h).status_code == 200
    db.session.execute(db.delete(Membership).where(
        Membership.user_id == member.id, Membership.workspace_id == default_ws.id))
    db.session.commit()
    for url in ("/api/v1/auth/me", G):
        r = client.get(url, headers=h)
        assert r.status_code == 401, url
        assert "membership revoked" in r.json["message"]


def test_invite_referrer_policy_and_access_log_redacts_token(client, db, owner, caplog):
    from platform_app.core.invites import create_invite
    inv, token = create_invite(
        db.session.execute(db.select(Workspace).filter_by(slug="default")).scalar_one(),
        "viewer", owner)
    db.session.commit()
    with caplog.at_level(logging.INFO, logger="platform.access"):
        r = client.get(f"/invite/{token}")
    assert r.status_code == 200
    assert r.headers.get("Referrer-Policy") == "no-referrer"
    fmt = JsonFormatter()
    logged = "\n".join(fmt.format(rec) for rec in caplog.records if rec.name == "platform.access")
    assert "/invite/<redacted>" in logged
    assert token not in logged
    assert f"/invite/{token}" not in logged


def test_password_token_refuses_expiry_over_90_days(client, member):
    r = client.post("/api/v1/auth/token", json={
        "email": member.email, "password": "password123", "expires": "120d"})
    assert r.status_code == 400
    assert "90 days" in r.json["message"]
