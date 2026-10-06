"""/api/v1/series, /api/v1/connectors, /api/v1/ingest-runs: roles and series:read / series:write.

Reads need viewer; writes are platform-owner only (owner of the default workspace)."""
import pytest

from platform_app.core.auth.tokens import issue_token
from platform_app.core.data import upsert_observations
from platform_app.core.data.refresh import add_series
from platform_app.core.jobs import run_pending
from platform_app.core.models import Job, Series, ServiceAccount, Workspace
from tests.data_helpers import offline_fred

S = "/api/v1/series"


@pytest.fixture()
def bot(db):
    def _bot(scopes, ceiling="admin"):
        ws = db.session.execute(db.select(Workspace).filter_by(slug="default")).scalar_one()
        sa = ServiceAccount(name=f"bot-{ceiling}-{'-'.join(scopes).replace(':', '_')}", workspace=ws,
                            role_ceiling=ceiling)
        db.session.add(sa)
        _, plaintext = issue_token(scopes=scopes, service_account=sa)
        db.session.commit()
        return {"Authorization": f"Bearer {plaintext}"}
    return _bot


@pytest.fixture()
def dgs10(db):
    s, _, _ = add_series("fred", "DGS10", fetch_metadata=False)
    upsert_observations(s.id, [("2026-09-28", 4.21), ("2026-09-29", 4.15), ("2026-10-01", 4.12),
                               ("2026-10-02", 4.09)])
    return s


def test_scopes_are_declared(app):
    from platform_app.core.scopes import enabled_scopes
    assert {"series:read", "series:write"} <= set(enabled_scopes())


def test_anonymous_is_refused(client, dgs10):
    assert client.get(S).status_code == 401
    assert client.get(f"{S}/{dgs10.id}/observations").status_code == 401


def test_viewer_reads(client, login, viewer, dgs10):
    login(viewer)
    rows = client.get(S).json
    assert [r["key"] for r in rows] == ["fred:DGS10"]
    assert client.get(S, query_string={"q": "dgs"}).json[0]["id"] == dgs10.id
    assert client.get(S, query_string={"source": "other"}).json == []
    d = client.get(f"{S}/{dgs10.id}").json
    assert d["observations"] == {"count": 4, "first_date": "2026-09-28", "latest_date": "2026-10-02"}
    assert client.get(f"{S}/999").status_code == 404


def test_observations_range_limit_order(client, login, viewer, dgs10):
    login(viewer)
    url = f"{S}/{dgs10.id}/observations"
    body = client.get(url).json
    assert body["count"] == 4 and body["observations"][0] == {"date": "2026-09-28", "value": 4.21}
    r = client.get(url, query_string={"start": "2026-09-29", "end": "2026-10-01"}).json
    assert [o["date"] for o in r["observations"]] == ["2026-09-29", "2026-10-01"]
    r = client.get(url, query_string={"limit": 2}).json   # most recent two, ascending
    assert [o["date"] for o in r["observations"]] == ["2026-10-01", "2026-10-02"]
    r = client.get(url, query_string={"limit": 2, "order": "desc"}).json
    assert [o["date"] for o in r["observations"]] == ["2026-10-02", "2026-10-01"]
    assert client.get(url, query_string={"start": "2026-10-02", "end": "2026-10-01"}).status_code == 422
    assert client.get(url, query_string={"limit": 0}).status_code == 422


def test_writes_are_platform_owner_only(client, login, member, viewer, admin_user, make_user, make_workspace,
                                       dgs10):
    other_ws = make_workspace("acme")
    other_owner = make_user("boss@acme.local", "owner", workspace=other_ws)  # owns a workspace, not the platform
    writes = [("post", S, {"source": "fred", "external_id": "UNRATE"}),
              ("post", f"{S}/{dgs10.id}/refresh", {}),
              ("put", f"{S}/{dgs10.id}/schedule", {"every": "1d"}),
              ("patch", f"{S}/{dgs10.id}/schedule", {"every": "1d"}),
              ("delete", f"{S}/{dgs10.id}/schedule", None)]
    for u in (viewer, member, admin_user, other_owner):
        login(u)
        assert client.get(S).status_code == 200   # reads stay at viewer
        for method, url, body in writes:
            r = getattr(client, method)(url, json=body) if body is not None else getattr(client, method)(url)
            assert r.status_code == 403, (u.email, method, url)
            assert "platform owner" in r.get_data(as_text=True)
        client.post("/logout")


def test_owner_adds_series_without_key(client, login, owner, db):
    login(owner)
    r = client.post(S, json={"source": "fred", "external_id": "DGS10", "refresh_every": "6h"})
    assert r.status_code == 201, r.json
    body = r.json
    assert body["key"] == "fred:DGS10" and body["schedule"]["every"] == "6h"
    assert "FRED_API_KEY" in body["note"] and body["job_id"]
    assert client.post(S, json={"source": "fred", "external_id": "DGS10"}).status_code == 409
    assert client.post(S, json={"source": "nope", "external_id": "X"}).status_code == 422
    assert client.post(S, json={"source": "fred", "external_id": "X", "refresh_every": "5s"}).status_code == 422
    assert client.post(S, json={"source": "fred"}).status_code == 422
    run_pending()  # the queued refresh runs and is logged as not configured
    runs = client.get("/api/v1/ingest-runs").json
    assert runs[0]["status"] == "not_configured" and runs[0]["trigger"] == "api"


def test_owner_add_then_job_fetches_metadata_and_values(app, client, login, owner, db):
    offline_fred(app)
    login(owner)
    r = client.post(S, json={"source": "fred", "external_id": "DGS10", "refresh_every": None})
    assert r.status_code == 201 and r.json["note"] is None and r.json["schedule"] is None
    run_pending()
    d = client.get(f"{S}/{r.json['id']}").json
    assert d["units"] == "Percent" and d["observations"]["count"] == 5
    assert d["metadata"]["source_url"].endswith("/DGS10")


def test_refresh_and_schedule_endpoints(client, login, owner, dgs10, db):
    login(owner)
    r = client.post(f"{S}/{dgs10.id}/refresh", json={"full": True})
    assert r.status_code == 202 and db.session.get(Job, r.json["job_id"]).payload["full"] is True
    assert client.post(f"{S}/{dgs10.id}/refresh").status_code == 202
    assert client.patch(f"{S}/{dgs10.id}/schedule", json={"enabled": False}).status_code == 422
    r = client.put(f"{S}/{dgs10.id}/schedule", json={"every": "1d"})
    assert r.status_code == 200 and r.json["every"] == "1d" and r.json["enabled"] is True
    r = client.patch(f"{S}/{dgs10.id}/schedule", json={"enabled": False})
    assert r.json["enabled"] is False and r.json["every"] == "1d"
    assert client.patch(f"{S}/{dgs10.id}/schedule", json={"every": "bad"}).status_code == 422
    assert client.delete(f"{S}/{dgs10.id}/schedule").status_code == 204
    db.session.expire_all()
    assert db.session.get(Series, dgs10.id).schedule is None


def test_connectors_endpoint_never_shows_key(app, client, login, viewer):
    login(viewer)
    fred = [c for c in client.get("/api/v1/connectors").json if c["name"] == "fred"][0]
    assert fred["configured"] is False and fred["env_key"] == "FRED_API_KEY"
    app.config["FRED_API_KEY"] = "sekrit-value"
    r = client.get("/api/v1/connectors")
    assert "sekrit-value" not in r.get_data(as_text=True)
    assert [c for c in r.json if c["name"] == "fred"][0]["configured"] is True


def test_tokens_need_series_scopes(client, bot, dgs10):
    read = bot(["series:read"])
    assert client.get(S, headers=read).status_code == 200
    assert client.get(f"{S}/{dgs10.id}/observations", headers=read).status_code == 200
    assert client.get("/api/v1/ingest-runs", headers=read).status_code == 200
    assert client.post(S, headers=read, json={"source": "fred", "external_id": "X"}).status_code == 403
    assert client.post(f"{S}/{dgs10.id}/refresh", headers=read).status_code == 403
    other = bot(["greetings:read"])
    assert client.get(S, headers=other).status_code == 403
    assert client.get(S, headers=bot(["*:read"])).status_code == 200


@pytest.mark.parametrize("scopes", [["series:write"], ["series:*"], ["series:read", "series:write"]])
def test_service_accounts_cannot_get_series_write(bot, scopes):
    from platform_app.core.auth.tokens import TokenError
    with pytest.raises(TokenError, match="platform owner"):
        bot(scopes)   # even with role ceiling admin, in the default workspace


def test_wildcard_bot_token_reads_but_cannot_write(client, bot, dgs10):
    for scopes in (["*:*"], ["*:write", "series:read"]):
        h = bot(scopes)
        if "*:*" in scopes:
            assert client.get(S, headers=h).status_code == 200
        assert client.post(S, headers=h, json={"source": "fred", "external_id": "UNRATE"}).status_code == 403
        assert client.post(f"{S}/{dgs10.id}/refresh", headers=h).status_code == 403


def test_bot_token_with_series_write_row_is_still_refused(client, db, dgs10):
    """Defense in depth: a token row that somehow holds series:write (bypassing issue_token)."""
    from platform_app.core.models import ApiToken
    ws = db.session.execute(db.select(Workspace).filter_by(slug="default")).scalar_one()
    sa = ServiceAccount(name="sneaky", workspace=ws, role_ceiling="admin")
    db.session.add(sa)
    tok, plaintext = ApiToken.issue(workspace=ws, scopes=["series:write"], service_account=sa)
    db.session.commit()
    assert not tok.allows("series:write")
    h = {"Authorization": f"Bearer {plaintext}"}
    assert client.post(S, headers=h, json={"source": "fred", "external_id": "UNRATE"}).status_code == 403


def test_platform_owner_token_writes(client, db, owner, dgs10):
    ws = db.session.execute(db.select(Workspace).filter_by(slug="default")).scalar_one()
    _, plaintext = issue_token(scopes=["series:read", "series:write"], user=owner, workspace=ws)
    db.session.commit()
    h = {"Authorization": f"Bearer {plaintext}"}
    r = client.post(S, headers=h, json={"source": "fred", "external_id": "CPIAUCSL"})
    assert r.status_code == 201, r.json
    assert client.post(f"{S}/{dgs10.id}/refresh", headers=h).status_code == 202
    assert client.get(S, headers=h).status_code == 200


def test_user_tokens_of_non_owners_cannot_get_series_write(client, db, admin_user, make_user, make_workspace,
                                                           dgs10):
    from platform_app.core.auth.tokens import TokenError
    default = db.session.execute(db.select(Workspace).filter_by(slug="default")).scalar_one()
    other_ws = make_workspace("acme")
    boss = make_user("boss@acme.local", "owner", workspace=other_ws)
    for user, ws in ((admin_user, default), (boss, other_ws)):
        with pytest.raises(TokenError, match="platform owner"):
            issue_token(scopes=["series:write"], user=user, workspace=ws)
        db.session.rollback()
        _, plaintext = issue_token(scopes=["*:*"], user=user, workspace=ws)   # wildcard: allowed, but no series:write
        db.session.commit()
        h = {"Authorization": f"Bearer {plaintext}"}
        assert client.get(S, headers=h).status_code == 200
        assert client.post(f"{S}/{dgs10.id}/refresh", headers=h).status_code == 403


def test_password_token_series_write_only_for_platform_owner(client, owner, admin_user, dgs10):
    def ask(user, scopes):
        return client.post("/api/v1/auth/token", json={"email": user.email, "password": "password123",
                                                         "scopes": scopes})
    r = ask(admin_user, ["series:read", "series:write"])
    assert r.status_code == 400 and "platform owner" in r.json["message"]
    r = ask(owner, ["series:read", "series:write"])
    assert r.status_code == 201, r.json
    h = {"Authorization": f"Bearer {r.json['token']}"}
    assert client.post(f"{S}/{dgs10.id}/refresh", headers=h).status_code == 202


def test_demoted_owner_token_loses_series_write(client, db, owner, make_user, dgs10):
    from platform_app.core.workspaces import set_membership
    ws = db.session.execute(db.select(Workspace).filter_by(slug="default")).scalar_one()
    make_user("owner2@test.local", "owner")   # keep a second owner so the first can be demoted
    _, plaintext = issue_token(scopes=["series:write"], user=owner, workspace=ws)
    db.session.commit()
    h = {"Authorization": f"Bearer {plaintext}"}
    assert client.post(f"{S}/{dgs10.id}/refresh", headers=h).status_code == 202
    set_membership(owner, ws, "admin")
    db.session.commit()
    assert client.post(f"{S}/{dgs10.id}/refresh", headers=h).status_code == 403


def test_cli_refuses_series_write_for_service_accounts(app, db):
    runner = app.test_cli_runner()
    r = runner.invoke(args=["service-accounts", "create", "macro-bot", "--role", "admin"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(args=["tokens", "create", "--service-account", "macro-bot",
                            "--scopes", "series:read,series:write"])
    assert r.exit_code != 0 and "platform owner" in r.output
    r = runner.invoke(args=["tokens", "create", "--service-account", "macro-bot", "--scopes", "series:read"])
    assert r.exit_code == 0, r.output


def test_openapi_documents_series_scopes(client):
    spec = client.get("/openapi.json").json
    op = spec["paths"]["/api/v1/series"]["post"]
    assert op["x-required-scopes"] == ["series:write"]
    assert spec["paths"]["/api/v1/series/{series_id}/observations"]["get"]["x-required-scopes"] == ["series:read"]


def test_openapi_says_series_write_is_platform_owner_only(client):
    desc = client.get("/openapi.json").json["components"]["securitySchemes"]["bearerAuth"]["description"]
    assert "`series:write` (shared series) is platform-owner only" in desc
