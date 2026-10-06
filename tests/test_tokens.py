"""Service accounts and scoped API tokens."""
import hashlib
import logging
import re
from datetime import timedelta

import pytest

from platform_app.apps.demo.models import Greeting, Product
from platform_app.core.auth.tokens import TokenError, issue_token, parse_expires
from platform_app.core.models import ApiToken, ServiceAccount, Workspace
from platform_app.core.utils import utcnow

G, P = "/api/v1/greetings", "/api/v1/products"


@pytest.fixture()
def default_ws(app, db):
    return db.session.execute(db.select(Workspace).filter_by(slug="default")).scalar_one()


@pytest.fixture()
def bot(db, default_ws):
    """bot(scopes, ceiling="admin", workspace=None) -> (headers, ApiToken, plaintext)."""
    def _bot(scopes, ceiling="admin", workspace=None, name=None, **kw):
        ws = workspace or default_ws
        sa = ServiceAccount(name=name or f"bot-{ceiling}-{len(scopes)}-{id(scopes)}", workspace=ws,
                            role_ceiling=ceiling)
        db.session.add(sa)
        tok, plaintext = issue_token(scopes=scopes, service_account=sa, **kw)
        db.session.commit()
        return {"Authorization": f"Bearer {plaintext}"}, tok, plaintext
    return _bot


@pytest.fixture()
def rows(db, default_ws):
    g = Greeting(name="seed", message="hello", workspace_id=default_ws.id)
    p = Product(name="Rye", price=4.5, in_stock=True, workspace_id=default_ws.id)
    db.session.add_all([g, p])
    db.session.commit()
    return {"greeting": g.id, "product": p.id}


def _status(client, method, url, h, json=None):
    return getattr(client, method)(url, headers=h, json=json).status_code


# --- scopes x role ceiling ---------------------------------------------------------------
def test_read_scope_reaches_only_reads_of_that_resource(client, bot, rows):
    h, _, _ = bot(["greetings:read"], ceiling="admin")
    assert _status(client, "get", G, h) == 200
    assert _status(client, "get", f"{G}/{rows['greeting']}", h) == 200
    assert _status(client, "post", G, h, {"name": "b", "message": "m"}) == 403
    assert _status(client, "patch", f"{G}/{rows['greeting']}", h, {"message": "x"}) == 403
    assert _status(client, "delete", f"{G}/{rows['greeting']}", h) == 403
    assert _status(client, "get", P, h) == 403                    # other resource
    assert _status(client, "get", f"{P}/{rows['product']}", h) == 403
    assert _status(client, "get", "/api/v1/users", h) == 403
    me = client.get("/api/v1/auth/me", headers=h).json          # any token may introspect
    assert me["kind"] == "service_account" and me["role"] == "admin" and me["token"]["scopes"] == ["greetings:read"]


def test_write_scope_without_read_and_ceiling_limits(client, bot, rows):
    h, _, _ = bot(["products:write"], ceiling="member")
    assert _status(client, "get", P, h) == 403                    # write does not imply read
    r = client.post(P, headers=h, json={"name": "Bot loaf", "price": 3.0})
    assert r.status_code == 201
    assert _status(client, "patch", f"{P}/{r.json['id']}", h, {"price": 3.5}) == 200
    assert _status(client, "delete", f"{P}/{r.json['id']}", h) == 403   # delete needs admin; ceiling is member
    assert _status(client, "post", G, h, {"name": "b", "message": "m"}) == 403  # other resource
    h_admin, _, _ = bot(["products:write"], ceiling="admin", name="admin-bot")
    assert _status(client, "delete", f"{P}/{r.json['id']}", h_admin) == 204


def test_wildcard_read_is_still_capped_by_the_ceiling(client, bot, rows):
    h, _, _ = bot(["*:read"], ceiling="viewer")
    assert _status(client, "get", G, h) == 200 and _status(client, "get", P, h) == 200
    assert _status(client, "post", G, h, {"name": "b", "message": "m"}) == 403
    assert _status(client, "post", P, h, {"name": "x", "price": 1.0}) == 403
    assert _status(client, "get", "/api/v1/users", h) == 403      # users:read matches, role viewer < admin
    h2, _, _ = bot(["products:write", "products:read"], ceiling="viewer", name="viewer-writer")
    assert _status(client, "post", P, h2, {"name": "x", "price": 1.0}) == 403  # scope yes, ceiling no
    h3, _, _ = bot(["greetings:*"], ceiling="member", name="all-greetings")
    gid = client.post(G, headers=h3, json={"name": "bot", "message": "beep"}).json["id"]
    assert _status(client, "delete", f"{G}/{gid}", h3) == 204


def test_bot_writes_have_no_human_author(client, bot, db):
    h, _, _ = bot(["greetings:write", "greetings:read"], ceiling="member")
    r = client.post(G, headers=h, json={"name": "bot", "message": "beep"})
    assert r.status_code == 201 and r.json["author_id"] is None


def test_tokens_only_reach_endpoints_that_declare_scopes(client, bot, rows):
    h, _, _ = bot(["*:*"], ceiling="admin")
    assert _status(client, "get", G, h) == 200
    for url in ("/api/greetings", "/dashboard", "/admin/", "/team", "/"):
        assert _status(client, "get", url, h) == 403, url
    assert _status(client, "post", "/api/v1/auth/token", h, {"email": "a@b.c", "password": "x"}) == 403


# --- invalid tokens ----------------------------------------------------------------------
def test_expired_revoked_disabled_and_unknown_tokens_get_401(client, db, bot, rows):
    h_exp, tok_exp, _ = bot(["greetings:read"], name="exp")
    tok_exp.expires_at = utcnow() - timedelta(seconds=1)
    h_rev, tok_rev, _ = bot(["greetings:read"], name="rev")
    tok_rev.revoked_at = utcnow()
    h_dis, tok_dis, _ = bot(["greetings:read"], name="dis")
    tok_dis.service_account.disabled = True
    db.session.commit()
    for h, why in ((h_exp, "expired"), (h_rev, "revoked"), (h_dis, "disabled")):
        r = client.get(G, headers=h)  # a public endpoint: no silent fallback to anonymous
        assert r.status_code == 401 and why in r.json["message"], why
        assert "invalid_token" in r.headers["WWW-Authenticate"]
    assert client.get(G, headers={"Authorization": "Bearer hdbt_not-a-real-token"}).status_code == 401
    assert client.get(G, headers={"Authorization": "Bearer garbage"}).status_code == 401
    h_ok, tok_ok, _ = bot(["greetings:read"], name="ok", expires="1d")
    assert client.get(G, headers=h_ok).status_code == 200


def test_user_owned_token_inactive_user_gets_401(client, db, member, default_ws):
    tok, plaintext = issue_token(scopes=["greetings:read"], user=member, workspace=default_ws)
    db.session.commit()
    h = {"Authorization": f"Bearer {plaintext}"}
    me = client.get("/api/v1/auth/me", headers=h).json
    assert me["kind"] == "user" and me["role"] == "member" and me["email"] == member.email
    assert client.get(G, headers=h).status_code == 200
    assert client.post(G, headers=h, json={"name": "a", "message": "b"}).status_code == 403  # scope
    member.active = False
    db.session.commit()
    assert client.get(G, headers=h).status_code == 401


# --- workspaces --------------------------------------------------------------------------
def test_token_is_pinned_to_its_workspace(client, db, bot, rows, make_workspace, default_ws):
    other = make_workspace("bots-only")
    db.session.add(Greeting(name="b", message="in bots-only", workspace_id=other.id))
    db.session.commit()
    h, tok, _ = bot(["*:read", "greetings:write"], ceiling="admin", workspace=other)
    assert tok.workspace_id == other.id
    assert [g["message"] for g in client.get(G, headers=h).json] == ["in bots-only"]
    assert client.get(f"{G}/{rows['greeting']}", headers=h).status_code == 404       # default ws row
    assert client.delete(f"{G}/{rows['greeting']}", headers=h).status_code == 404
    for key in ("default", str(default_ws.id)):
        r = client.get(G, headers={**h, "X-Workspace": key})
        assert r.status_code == 403 and "pinned" in r.json["message"]
    assert client.get(G, headers={**h, "X-Workspace": "bots-only"}).status_code == 200
    assert client.get(G, headers={**h, "X-Workspace": str(other.id)}).status_code == 200


def test_user_token_must_be_pinned_to_a_member_workspace(db, member, make_workspace):
    with pytest.raises(TokenError):
        issue_token(scopes=["greetings:read"], user=member, workspace=make_workspace("not-mine"))


# --- storage, usage, logging ---------------------------------------------------------------
def test_last_used_at_updates(client, db, bot):
    h, tok, _ = bot(["greetings:read"])
    assert tok.last_used_at is None
    client.get(G, headers=h)
    db.session.expire_all()
    first = db.session.get(ApiToken, tok.id).last_used_at
    assert first is not None
    db.session.get(ApiToken, tok.id).last_used_at = first - timedelta(minutes=5)
    db.session.commit()
    client.get(G, headers=h)
    db.session.expire_all()
    assert db.session.get(ApiToken, tok.id).last_used_at > first - timedelta(minutes=5)


def test_only_the_hash_is_stored_and_never_logged(app, client, db, default_ws, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    sa = ServiceAccount(name="logger-bot", workspace=default_ws, role_ceiling="viewer")
    db.session.add(sa)
    db.session.commit()
    r = app.test_cli_runner().invoke(args=["tokens", "create", "--service-account", "logger-bot",
                                           "--scopes", "greetings:read", "--expires", "30d"])
    assert r.exit_code == 0, r.output
    plaintext = re.search(r"^(hdbt_\S+)$", r.output, re.M).group(1)
    assert r.output.count(plaintext) == 1
    tok = db.session.execute(db.select(ApiToken).filter_by(service_account_id=sa.id)).scalar_one()
    assert tok.token_hash == hashlib.sha256(plaintext.encode()).hexdigest()
    assert tok.prefix == plaintext[:12] and len(plaintext) > 40
    row = db.session.execute(db.text("SELECT * FROM api_tokens WHERE id = :i"), {"i": tok.id}).mappings().one()
    assert not any(plaintext in str(v) for v in row.values())
    client.get(G, headers={"Authorization": f"Bearer {plaintext}"})
    client.get(G, headers={"Authorization": f"Bearer {plaintext}x"})  # rejected attempt is logged too
    from platform_app.core.observability import JsonFormatter
    fmt = JsonFormatter()
    logged = "\n".join(fmt.format(rec) for rec in caplog.records) + capsys.readouterr().out
    assert "api token created" in logged and tok.prefix in logged and f'"token_id": {tok.id}' in logged
    assert plaintext not in logged
    listed = app.test_cli_runner().invoke(args=["tokens", "list"]).output
    assert tok.prefix in listed and plaintext not in listed


def test_legacy_user_bearer_tokens_still_work(client, db, owner, member, token_for, rows):
    h = token_for(member)  # hdb_... personal token: full access of the user, no scopes involved
    assert client.post(G, headers=h, json={"name": "a", "message": "b"}).status_code == 201
    assert client.get(P, headers=h).status_code == 200
    assert client.get("/api/v1/auth/me", headers=h).json["token"] is None
    assert client.get("/api/v1/users", headers=token_for(owner)).status_code == 200


# --- CLI ---------------------------------------------------------------------------------
def test_cli_service_accounts_and_tokens(app, db, owner):
    run = app.test_cli_runner().invoke
    r = run(args=["service-accounts", "create", "ci-bot", "--role", "member", "--created-by", "owner@test.local"])
    assert r.exit_code == 0, r.output
    assert run(args=["service-accounts", "create", "ci-bot"]).exit_code != 0             # duplicate
    assert run(args=["service-accounts", "create", "boss-bot", "--role", "owner"]).exit_code != 0  # no owner bots
    r = run(args=["tokens", "create", "--service-account", "ci-bot", "--scopes", "greetings:read,nope:read"])
    assert r.exit_code != 0 and "matches no declared scope" in r.output
    r = run(args=["tokens", "create", "--service-account", "ci-bot", "--scopes", "greetings:read", "--expires", "soon"])
    assert r.exit_code != 0
    r = run(args=["tokens", "create", "--service-account", "ci-bot", "--scopes", "*:read,greetings:write",
                  "--expires", "never", "--name", "ci"])
    assert r.exit_code == 0 and "expires: never" in r.output
    tok = db.session.execute(db.select(ApiToken)).scalar_one()
    assert tok.scopes == ["*:read", "greetings:write"] and tok.expires_at is None
    assert f"#{tok.id}" in run(args=["tokens", "list"]).output
    assert run(args=["tokens", "revoke", tok.prefix + "..."]).exit_code == 0
    db.session.expire_all()
    assert db.session.get(ApiToken, tok.id).revoked_at is not None
    assert f"#{tok.id}" not in run(args=["tokens", "list"]).output
    assert "revoked" in run(args=["tokens", "list", "--all"]).output
    assert "greetings:write" in run(args=["tokens", "scopes"]).output
    assert run(args=["service-accounts", "disable", "ci-bot"]).exit_code == 0
    assert db.session.execute(db.select(ServiceAccount)).scalar_one().disabled
    r = run(args=["tokens", "create", "--user", "owner@test.local", "--workspace", "default", "--scopes", "users:read"])
    assert r.exit_code == 0, r.output


def test_parse_expires():
    now = utcnow()
    assert parse_expires("90d", now) == now + timedelta(days=90)
    assert parse_expires("12h", now) == now + timedelta(hours=12)
    assert parse_expires("never", now, allow_never=True) is None
    with pytest.raises(TokenError, match="never"):
        parse_expires("never", now)
    with pytest.raises(TokenError, match="90 days"):
        parse_expires("91d", now)
    with pytest.raises(TokenError, match="90 days"):
        parse_expires((now + timedelta(days=91)).date().isoformat(), now)
    for bad in ("0d", "soon", "2000-01-01"):
        with pytest.raises(TokenError):
            parse_expires(bad, now)


def test_issue_token_caps_expiry_and_never_for_users(db, member, default_ws):
    with pytest.raises(TokenError, match="90 days"):
        issue_token(scopes=["*:read"], user=member, workspace=default_ws, expires="120d")
    with pytest.raises(TokenError, match="never"):
        issue_token(scopes=["*:read"], user=member, workspace=default_ws, expires="never")
    sa = ServiceAccount(name="never-bot", workspace=default_ws, role_ceiling="viewer")
    db.session.add(sa)
    tok, _ = issue_token(scopes=["*:read"], service_account=sa, expires="never")
    db.session.commit()
    assert tok.expires_at is None


# --- admin -------------------------------------------------------------------------------
def test_admin_issue_page_shows_plaintext_once_and_revokes(client, db, login, owner, default_ws):
    sa = ServiceAccount(name="admin-made", workspace=default_ws, role_ceiling="member")
    db.session.add(sa)
    db.session.commit()
    login(owner)
    assert b"Issue token" in client.get("/admin/admin_api_tokens/").data
    page = client.get("/admin/admin_api_tokens/issue/").data.decode()
    csrf = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', page).group(1)
    assert client.post("/admin/admin_api_tokens/issue/", data={
        "service_account": sa.id, "scopes": ["greetings:read"]}).status_code == 400  # no CSRF
    r = client.post("/admin/admin_api_tokens/issue/", data={
        "csrf_token": csrf, "service_account": sa.id, "scopes": ["greetings:read", "products:read"],
        "expires": "7d", "name": "from admin"})
    assert r.status_code == 201 and r.headers["Cache-Control"] == "no-store"
    plaintext = re.search(r"(hdbt_[\w-]+)", r.data.decode()).group(1)
    tok = db.session.execute(db.select(ApiToken).filter_by(service_account_id=sa.id)).scalar_one()
    assert tok.created_by_id == owner.id and tok.scopes == ["greetings:read", "products:read"]
    listing = client.get("/admin/admin_api_tokens/").data.decode()
    assert tok.prefix in listing and plaintext not in listing
    assert plaintext not in client.get(f"/admin/admin_api_tokens/details/?id={tok.id}").data.decode()
    assert plaintext not in client.get("/admin/admin_api_tokens/export/csv/").data.decode()
    assert client.get(G, headers={"Authorization": f"Bearer {plaintext}"}).status_code == 200
    list_page = client.get("/admin/admin_api_tokens/").data.decode()
    csrf = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', list_page).group(1)
    r = client.post("/admin/admin_api_tokens/action/", data={"action": "revoke", "rowid": [str(tok.id)],
                                                            "csrf_token": csrf})
    assert r.status_code == 302
    client.post("/logout")
    assert client.get(G, headers={"Authorization": f"Bearer {plaintext}"}).status_code == 401


def test_admin_token_views_are_platform_owner_only(client, login, member, make_workspace, make_user):
    login(member)
    assert client.get("/admin/admin_api_tokens/").status_code == 403
    assert client.get("/admin/admin_api_tokens/issue/").status_code == 403
    assert client.get("/admin/admin_service_accounts/").status_code == 403


# --- OpenAPI -----------------------------------------------------------------------------
def test_openapi_documents_bearer_scopes(client):
    spec = client.get("/openapi.json").json
    desc = spec["components"]["securitySchemes"]["bearerAuth"]["description"]
    assert "hdbt_" in desc and "`greetings:write`" in desc and "`products:read`" in desc
    assert spec["paths"]["/api/v1/greetings"]["post"]["x-required-scopes"] == ["greetings:write"]
    assert spec["paths"]["/api/v1/products"]["get"]["x-required-scopes"] == ["products:read"]
    assert spec["paths"]["/api/v1/users"]["get"]["x-required-scopes"] == ["users:read"]
    assert "X-Workspace" == spec["components"]["parameters"]["XWorkspace"]["name"]
