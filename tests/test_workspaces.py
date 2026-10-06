"""Workspaces, memberships, the role ladder and tenant isolation."""
import re

import pytest

from platform_app.apps.demo.models import Greeting, Product
from platform_app.core.auth.decorators import requires_role, roles_required
from platform_app.core.models import Membership, User, Workspace
from platform_app.core.workspaces import normalize_role, role_at_least


# --- roles -----------------------------------------------------------------------------
def test_role_ladder_and_legacy_names():
    assert role_at_least("owner", "viewer") and role_at_least("admin", "member") and role_at_least("member", "member")
    assert not role_at_least("viewer", "member") and not role_at_least("member", "admin")
    assert not role_at_least(None, "viewer")
    assert [normalize_role(r) for r in ("owner", "staff", "driver", "Admin")] == ["owner", "member", "viewer", "admin"]
    with pytest.raises(ValueError):
        normalize_role("baker")
    with pytest.raises(ValueError):
        requires_role("superuser")


@pytest.fixture()
def guarded(app):
    from flask import Blueprint
    bp = Blueprint("guarded", __name__)
    for role in ("viewer", "member", "admin", "owner"):
        bp.add_url_rule(f"/_g/{role}", f"g_{role}", requires_role(role)(lambda role=role: role))
    bp.add_url_rule("/_g/legacy", "g_legacy", roles_required("owner", "staff")(lambda: "ok"))
    app.register_blueprint(bp)
    return app


def test_requires_role_ladder_over_http(guarded, client, make_user, token_for):
    users = {r: make_user(f"{r}@ladder.local", r) for r in ("viewer", "member", "admin", "owner")}
    order = ["viewer", "member", "admin", "owner"]
    assert client.get("/_g/viewer").status_code == 302  # anonymous page -> login
    for who, u in users.items():
        h = token_for(u)
        for need in order:
            expected = 200 if order.index(who) >= order.index(need) else 403
            assert client.get(f"/_g/{need}", headers=h).status_code == expected, (who, need)
        # the shim: roles_required("owner", "staff") == at least member
        assert client.get("/_g/legacy", headers=h).status_code == (200 if who != "viewer" else 403)
    nobody = make_user("nobody@ladder.local", None)  # signed in, no workspace
    assert client.get("/_g/viewer", headers=token_for(nobody)).status_code == 403


def test_has_role_uses_the_current_workspace(owner, viewer, make_workspace, make_user):
    assert owner.has_role("owner", "staff") and owner.is_owner and owner.is_platform_owner
    assert viewer.has_role("driver") and not viewer.has_role("member") and not viewer.is_platform_owner
    other = make_workspace("bakery")
    boss = make_user("boss@bakery.local", "owner", workspace=other)
    assert boss.has_role("owner") and not boss.is_platform_owner  # owns a workspace, not the platform


# --- current workspace selection ---------------------------------------------------------
def test_header_session_and_first_workspace(client, db, login, make_workspace, make_user, token_for):
    a, b = make_workspace("alpha"), make_workspace("beta")
    u = make_user("both@test.local", "viewer", workspace=a)
    db.session.add(Membership(user=u, workspace=b, role="admin"))
    db.session.commit()
    h = token_for(u)
    me = client.get("/api/v1/auth/me", headers=h).json
    assert me["workspace"] == "alpha" and me["role"] == "viewer"  # first membership
    assert [(w["slug"], w["role"]) for w in me["workspaces"]] == [("alpha", "viewer"), ("beta", "admin")]
    for key in ("beta", str(b.id)):  # by slug or id
        me = client.get("/api/v1/auth/me", headers={**h, "X-Workspace": key}).json
        assert me["workspace"] == "beta" and me["role"] == "admin"
    r = client.get("/api/v1/auth/me", headers={**h, "X-Workspace": "default"})
    assert r.status_code == 403 and r.is_json  # not a member there
    assert client.get("/api/v1/auth/me", headers={**h, "X-Workspace": "nope"}).status_code == 403

    # pages: the switcher stores the choice in the session
    login(u)
    html = client.get("/dashboard").data.decode()
    assert 'data-workspace="alpha"' in html and 'name="workspace"' in html
    r = client.post("/workspace", data={"workspace": "beta", "next": "/dashboard"})
    assert r.status_code == 302 and r.location.endswith("/dashboard")
    assert 'data-workspace="beta"' in client.get("/dashboard").data.decode()
    assert client.post("/workspace", data={"workspace": "default"}).status_code == 403
    client.post("/logout")
    login(u)  # a new login starts in the first workspace again
    assert 'data-workspace="alpha"' in client.get("/dashboard").data.decode()


def test_anonymous_sees_default_workspace_only(client, db, make_workspace):
    other = make_workspace("private")
    db.session.add_all([Greeting(name="pub", message="public hello"),
                        Greeting(name="priv", message="secret hello", workspace_id=other.id)])
    db.session.commit()
    rows = client.get("/api/v1/greetings").json
    assert [g["message"] for g in rows] == ["public hello"]
    r = client.get("/api/v1/greetings", headers={"X-Workspace": "private"})
    assert r.status_code == 401
    assert b"secret hello" not in client.get("/").data


def test_rows_default_to_the_current_workspace(client, db, make_workspace, make_user, token_for):
    ws = make_workspace("gamma")
    u = make_user("g@test.local", "member", workspace=ws)
    r = client.post("/api/v1/greetings", json={"name": "a", "message": "in gamma"}, headers=token_for(u))
    assert r.status_code == 201 and r.json["workspace_id"] == ws.id
    g = Greeting(name="cli", message="no request")  # outside a request: the default workspace
    db.session.add(g)
    db.session.commit()
    assert g.workspace.slug == "default"


# --- isolation ---------------------------------------------------------------------------
@pytest.fixture()
def two_tenants(db, make_workspace, make_user, token_for):
    """Workspace A (default) and workspace B, each with an owner and one greeting + product."""
    a = db.session.execute(db.select(Workspace).filter_by(slug="default")).scalar_one()
    b = make_workspace("tenant-b")
    ua = make_user("a@test.local", "owner", workspace=a)
    ub = make_user("b@test.local", "owner", workspace=b)
    rows = {}
    for ws, tag in ((a, "A"), (b, "B")):
        g = Greeting(name=f"from {tag}", message=f"greeting of {tag}", workspace_id=ws.id)
        p = Product(name=f"product of {tag}", price=1.0, in_stock=True, workspace_id=ws.id)
        db.session.add_all([g, p])
        db.session.commit()
        rows[tag] = {"greeting": g.id, "product": p.id}
    return {"A": (ua, token_for(ua), rows["A"]), "B": (ub, token_for(ub), rows["B"])}


def test_api_isolation_between_workspaces(client, db, two_tenants):
    _, ha, rows_a = two_tenants["A"]
    _, hb, rows_b = two_tenants["B"]
    for url, kind in (("/api/v1/greetings", "greeting"), ("/api/v1/products", "product")):
        mine, theirs = rows_a[kind], rows_b[kind]
        assert [o["id"] for o in client.get(url, headers=ha).json] == [mine]
        assert [o["id"] for o in client.get(url, headers=hb).json] == [theirs]
        assert client.get(f"{url}/{theirs}", headers=ha).status_code == 404
        assert client.patch(f"{url}/{theirs}", json={"name": "hijacked"}, headers=ha).status_code == 404
        assert client.put(f"{url}/{theirs}", json={"name": "hijacked"}, headers=ha).status_code == 404
        assert client.delete(f"{url}/{theirs}", headers=ha).status_code == 404
        assert client.get(url, headers={**ha, "X-Workspace": "tenant-b"}).status_code == 403
        assert client.get(f"{url}/{theirs}", headers=hb).status_code == 200  # untouched
    assert db.session.get(Greeting, rows_b["greeting"]).name == "from B"
    assert db.session.get(Product, rows_b["product"]).name == "product of B"
    # creating through the API lands in the caller's workspace, never the other one
    r = client.post("/api/v1/greetings", json={"name": "x", "message": "new in A"},
                    headers={**ha, "X-Workspace": "default"})
    assert r.json["workspace_id"] == db.session.get(Greeting, rows_a["greeting"]).workspace_id
    assert "new in A" not in [g["message"] for g in client.get("/api/v1/greetings", headers=hb).json]


def test_page_isolation_between_workspaces(client, login, two_tenants):
    ua, _, _ = two_tenants["A"]
    ub, _, _ = two_tenants["B"]
    login(ub)
    home = client.get("/").data.decode()
    assert "greeting of B" in home and "greeting of A" not in home
    legacy = client.get("/api/greetings").json
    assert [g["message"] for g in legacy["greetings"]] == ["greeting of B"]
    client.post("/greetings", data={"name": "B2", "message": "posted from B page"})
    team = client.get("/team").data.decode()
    assert "b@test.local" in team and "a@test.local" not in team
    client.post("/logout")
    login(ua)
    home = client.get("/").data.decode()
    assert "greeting of A" in home and "greeting of B" not in home and "posted from B page" not in home
    assert "b@test.local" not in client.get("/team").data.decode()
    assert "b@test.local" not in str(client.get("/api/v1/users").json)


# --- admin -------------------------------------------------------------------------------
def _csrf(client, url):
    page = client.get(url).data.decode()
    return re.search(r'id="csrf_token" name="csrf_token" type="hidden" value="([^"]+)"', page).group(1)


def test_owner_manages_workspaces_and_memberships(client, db, login, owner, viewer):
    login(owner)
    assert client.get("/admin/admin_workspaces/").status_code == 200
    r = client.post("/admin/admin_workspaces/new/", data={"csrf_token": _csrf(client, "/admin/admin_workspaces/new/"),
                                                          "slug": "Field-Team", "name": "Field team"})
    assert r.status_code == 302
    ws = db.session.execute(db.select(Workspace).filter_by(slug="field-team")).scalar_one()
    r = client.post("/admin/admin_memberships/new/", data={
        "csrf_token": _csrf(client, "/admin/admin_memberships/new/"),
        "user": str(viewer.id), "workspace": str(ws.id), "role": "admin"})
    assert r.status_code == 302
    m = db.session.execute(db.select(Membership).filter_by(user_id=viewer.id, workspace_id=ws.id)).scalar_one()
    assert m.role == "admin"
    # duplicate membership is refused
    client.post("/admin/admin_memberships/new/", data={
        "csrf_token": _csrf(client, "/admin/admin_memberships/new/"),
        "user": str(viewer.id), "workspace": str(ws.id), "role": "viewer"})
    assert db.session.execute(db.select(db.func.count(Membership.id)).filter_by(
        user_id=viewer.id, workspace_id=ws.id)).scalar() == 1
    # the last owner of a workspace cannot be demoted or removed
    om = db.session.execute(db.select(Membership).filter_by(user_id=owner.id)).scalar_one()
    r = client.post(f"/admin/admin_memberships/edit/?id={om.id}", follow_redirects=True, data={
        "csrf_token": _csrf(client, f"/admin/admin_memberships/edit/?id={om.id}"),
        "user": str(owner.id), "workspace": str(om.workspace_id), "role": "viewer"})
    assert b"needs at least one owner" in r.data
    r = client.post("/admin/admin_memberships/delete/", follow_redirects=True, data={
        "csrf_token": _csrf(client, "/admin/admin_memberships/"), "id": str(om.id)})
    assert b"needs at least one owner" in r.data
    db.session.expire_all()
    assert db.session.get(Membership, om.id).role == "owner"
    # with a second owner the same demotion goes through
    vm = db.session.execute(db.select(Membership).filter_by(user_id=viewer.id, workspace_id=om.workspace_id)).scalar_one()
    vm.role = "owner"
    db.session.commit()
    r = client.post(f"/admin/admin_memberships/edit/?id={vm.id}", data={
        "csrf_token": _csrf(client, f"/admin/admin_memberships/edit/?id={vm.id}"),
        "user": str(viewer.id), "workspace": str(om.workspace_id), "role": "member"})
    assert r.status_code == 302
    db.session.expire_all()
    assert db.session.get(Membership, vm.id).role == "member"
    # the default workspace cannot be deleted
    default = db.session.execute(db.select(Workspace).filter_by(slug="default")).scalar_one()
    r = client.post("/admin/admin_workspaces/delete/", follow_redirects=True, data={
        "csrf_token": _csrf(client, "/admin/admin_workspaces/"), "id": str(default.id)})
    assert b"cannot be deleted" in r.data
    assert db.session.get(Workspace, default.id) is not None


def test_workspace_owner_is_not_platform_admin(client, login, make_workspace, make_user):
    boss = make_user("boss@else.local", "owner", workspace=make_workspace("elsewhere"))
    login(boss)
    assert client.get("/admin/").status_code == 403
    assert client.get("/admin/admin_workspaces/").status_code == 403
    assert "/admin/" not in client.get("/dashboard").data.decode()


# --- CLI ---------------------------------------------------------------------------------
def test_seed_puts_dev_owner_in_default_workspace(app, db):
    app.config.update(DEV_OWNER_EMAIL="dev@test.local", DEV_OWNER_PASSWORD="dev-pass-123")
    runner = app.test_cli_runner()
    assert runner.invoke(args=["seed"]).exit_code == 0
    assert runner.invoke(args=["seed"]).exit_code == 0  # idempotent
    u = db.session.execute(db.select(User).filter_by(email="dev@test.local")).scalar_one()
    assert [(m.workspace.slug, m.role) for m in u.memberships] == [("default", "owner")]
    assert u.is_platform_owner


def test_cli_create_user_and_workspaces(app, db, owner):
    runner = app.test_cli_runner()
    r = runner.invoke(args=["create-user", "s@test.local", "--role", "staff", "--password", "pw123456"])
    assert r.exit_code == 0, r.output
    u = db.session.execute(db.select(User).filter_by(email="s@test.local")).scalar_one()
    assert u.workspace_role == "member"
    r = runner.invoke(args=["workspaces", "create", "north", "--owner", "s@test.local"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(args=["workspaces", "add-member", "north", "owner@test.local", "--role", "viewer"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(args=["workspaces", "add-member", "north", "s@test.local", "--role", "viewer"])
    assert r.exit_code != 0 and "at least one owner" in r.output
    out = runner.invoke(args=["workspaces", "list"]).output
    assert "north" in out and "2 member(s)" in out
    assert runner.invoke(args=["workspaces", "create", "north", "--owner", "s@test.local"]).exit_code != 0


# --- review fixes: no silent default workspace in requests, no all-digit slugs ----------
def test_request_without_workspace_never_falls_back_to_default(app, db, owner):
    from platform_app.core.models.workspace import NoWorkspaceError
    from platform_app.core.workspaces import _ENV_KEY
    with app.test_request_context("/"):
        from flask import request
        request.environ[_ENV_KEY] = (None, None)  # resolved: this request has no workspace
        db.session.add(Greeting(name="x", message="no workspace"))
        with pytest.raises(NoWorkspaceError) as exc:
            db.session.commit()
        assert exc.value.code == 403
        db.session.rollback()
        # core insert without the ORM hits the column default, which refuses too
        with pytest.raises(Exception, match="No current workspace"):
            db.session.execute(Greeting.__table__.insert().values(name="y", message="core"))
        db.session.rollback()
    assert db.session.execute(db.select(Greeting).filter(Greeting.name.in_(["x", "y"]))).first() is None


def test_outside_requests_rows_still_default_to_default_workspace(app, db, owner):
    default = db.session.execute(db.select(Workspace).filter_by(slug="default")).scalar_one()
    g = Greeting(name="cli", message="from a job")
    db.session.add(g)
    db.session.commit()
    assert g.workspace_id == default.id
    db.session.execute(Greeting.__table__.insert().values(name="core", message="from seed"))
    assert db.session.execute(db.select(Greeting.workspace_id).filter_by(name="core")).scalar() == default.id


def test_member_without_workspace_gets_403_when_posting(client, db, login, make_user):
    loner = make_user("loner@test.local", None)
    login(loner)
    before = db.session.execute(db.select(db.func.count(Greeting.id))).scalar()
    assert client.post("/greetings", json={"name": "a", "message": "b"}).status_code == 403
    assert db.session.execute(db.select(db.func.count(Greeting.id))).scalar() == before


@pytest.mark.parametrize("slug", ["42", "007", " 12 "])
def test_digit_only_slugs_are_rejected_everywhere(app, client, db, login, owner, slug):
    with pytest.raises(ValueError, match="not only digits"):
        Workspace(slug=slug, name="digits")
    r = app.test_cli_runner().invoke(args=["workspaces", "create", slug, "--owner", owner.email])
    assert r.exit_code != 0 and "not only digits" in r.output
    login(owner)
    r = client.post("/admin/admin_workspaces/new/", data={
        "csrf_token": _csrf(client, "/admin/admin_workspaces/new/"), "slug": slug, "name": "digits"})
    assert r.status_code == 200 and b"not only digits" in r.data
    assert db.session.execute(db.select(Workspace).filter_by(name="digits")).first() is None
    assert Workspace(slug="team-42", name="ok").slug == "team-42"


# --- parent/child workspace match (before_flush) ----------------------------------------
def test_ref_child_must_share_parent_workspace(db, make_workspace):
    """Model-level guard: a plan entry cannot point at a recipe in another workspace (admin)."""
    from datetime import date

    from platform_app.apps.meals.models.plan_entry import PlanEntry
    from platform_app.apps.meals.models.recipe import Recipe
    from platform_app.core.testing import make_row
    from platform_app.core.workspaces import ensure_default_workspace

    home = ensure_default_workspace()
    other = make_workspace("other-ws-ref")
    local = make_row(Recipe, workspace_id=home.id, name="Local soup")
    foreign = make_row(Recipe, workspace_id=other.id, name="Foreign soup")
    assert local.workspace_id != foreign.workspace_id

    ok = PlanEntry(workspace_id=home.id, recipe_id=local.id, day=date(2026, 10, 6), meal="dinner")
    db.session.add(ok)
    db.session.flush()  # same workspace: allowed

    bad = PlanEntry(workspace_id=home.id, recipe_id=foreign.id, day=date(2026, 10, 7), meal="lunch")
    db.session.add(bad)
    with pytest.raises(ValueError, match="workspace"):
        db.session.flush()
    db.session.rollback()


def test_task_cannot_link_project_in_other_workspace(db, make_workspace):
    from platform_app.apps.projects.models.project import Project
    from platform_app.apps.projects.models.task import Task
    from platform_app.core.testing import make_row
    from platform_app.core.workspaces import ensure_default_workspace

    home = ensure_default_workspace()
    other = make_workspace("other-ws-task")
    project = make_row(Project, workspace_id=other.id, name="Elsewhere")
    task = Task(workspace_id=home.id, project_id=project.id, title="Cross link", status="todo")
    db.session.add(task)
    with pytest.raises(ValueError, match="workspace"):
        db.session.commit()
    db.session.rollback()
