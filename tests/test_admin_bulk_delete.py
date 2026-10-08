"""Admin bulk delete (the list page's Delete action) on every OwnerModelView (admin-bulk-delete-pg).

Flask-Admin 2.2 hands the selected row ids over as strings, and SQLAlchemy 2.1 binds them as
VARCHAR against an integer key: Postgres refuses that (a 500), SQLite does not mind. Core
OwnerModelView now turns them into the key's type first and refuses ids that are not one."""
import re
import uuid
from datetime import date

from platform_app.core.admin import OwnerModelView


def _uid():
    return uuid.uuid4().hex[:8]


def _project_task():
    from platform_app.apps.projects.models.project import Project
    from platform_app.apps.projects.models.task import Task
    return Task(project=Project(name="p-" + _uid()), title="t")


def _plan_entry():
    from platform_app.apps.meals.models.plan_entry import PlanEntry
    from platform_app.apps.meals.models.recipe import Recipe
    return PlanEntry(recipe=Recipe(name="r-" + _uid()), day=date(2025, 1, 1))


def _sell_only():
    from platform_app.apps.portfolio.models.holding import Holding
    from platform_app.apps.portfolio.models.transaction import Transaction
    h = Holding(symbol="S" + _uid(), quantity=0.0)
    return Transaction(holding=h, date=date(2025, 1, 1), kind="sell", quantity=1, price=1.0)


def _re_change():
    from platform_app.apps.realestate.models.change import Change
    from platform_app.apps.realestate.models.property import Property
    return Change(property=Property(name="c-" + _uid()), kind="price_drop", old_value="2", new_value="1",
                  price=1.0, observed_on=date(2025, 1, 1), alert=True)


def _factories():
    """endpoint -> zero-argument function returning one new, deletable row."""
    from platform_app.apps.commodities.models.commodity import Commodity
    from platform_app.apps.demo.models import Greeting
    from platform_app.apps.demo.models.product import Product
    from platform_app.apps.meals.models.recipe import Recipe
    from platform_app.apps.portfolio.models.holding import Holding
    from platform_app.apps.portfolio.models.scenario import Scenario
    from platform_app.apps.projects.models.project import Project
    from platform_app.apps.realestate.models.property import Property
    from platform_app.apps.realestate.models.watch_area import WatchArea
    from platform_app.core.models import Membership, User, Workspace
    from platform_app.core.models.series import Series, SeriesSchedule
    from platform_app.core.models.job import Job
    from platform_app.core.workspaces import ensure_default_workspace

    def _membership():
        ws = ensure_default_workspace()
        u = User(email=f"m-{_uid()}@test.local", name="m")
        u.set_password("password123")
        return Membership(user=u, workspace=ws, role="member")

    def _user():
        u = User(email=f"u-{_uid()}@test.local", name="u")
        u.set_password("password123")
        return u

    return {
        "admin_greetings": lambda: Greeting(name="g", message="m"),
        "admin_products": lambda: Product(name="p", price=1.0),
        "admin_commodities": lambda: Commodity(name="c", category="grain", unit="bu"),
        "admin_holdings": lambda: Holding(symbol="H" + _uid(), quantity=0.0),
        "admin_scenarios": lambda: Scenario(name="s"),
        "admin_pf_transactions": _sell_only,
        "admin_properties": lambda: Property(name="lot"),
        "admin_re_watch_areas": lambda: WatchArea(name="a-" + _uid(), center_lat=37.0, center_lon=-122.0,
                                                  radius_miles=10.0),
        "admin_re_changes": _re_change,
        "admin_recipes": lambda: Recipe(name="r-" + _uid()),
        "admin_plan_entries": _plan_entry,
        "admin_projects": lambda: Project(name="p-" + _uid()),
        "admin_tasks": _project_task,
        "admin_series": lambda: Series(source="test", external_id="X" + _uid()),
        "admin_series_schedules": lambda: SeriesSchedule(series=Series(source="test", external_id="Y" + _uid()),
                                                         interval_seconds=3600),
        "admin_jobs": lambda: Job(name="greeting_posted", status="done"),
        "admin_users": _user,
        "admin_workspaces": lambda: Workspace(slug="ws-" + _uid(), name="W"),
        "admin_memberships": _membership,
    }


def _delete_views(app):
    admin = app.extensions["admin"][0]
    return [v for v in admin._views if isinstance(v, OwnerModelView) and v.is_action_allowed("delete")]


def _csrf(client, endpoint):
    page = client.get(f"/admin/{endpoint}/").get_data(as_text=True)
    return re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', page).group(1)


def _bulk(client, endpoint, ids, csrf):
    return client.post(f"/admin/{endpoint}/action/",
                       data={"action": "delete", "rowid": [str(i) for i in ids], "csrf_token": csrf},
                       follow_redirects=True)


def test_bulk_delete_works_on_every_owner_admin_view(app, client, db, login, owner):
    views = _delete_views(app)
    factories = _factories()
    endpoints = {v.endpoint for v in views}
    # the list covers core and app views; a new view without a factory still gets the
    # nonexistent-id pass below, but these must stay covered with real rows
    assert {"admin_greetings", "admin_commodities", "admin_tasks", "admin_users", "admin_jobs",
            "admin_pf_transactions", "admin_re_watch_areas", "admin_re_changes"} <= endpoints
    login(owner)
    problems = []
    for v in views:
        make = factories.get(v.endpoint)
        csrf = _csrf(client, v.endpoint)
        if make is None:
            r = _bulk(client, v.endpoint, [987654321], csrf)
            if r.status_code != 200 or "successfully deleted" not in r.get_data(as_text=True):
                problems.append((v.endpoint, "no-factory pass", r.status_code))
            continue
        rows = []
        for _ in range(2):
            rows.append(make())
            db.session.add(rows[-1])
        db.session.commit()
        ids = [r.id for r in rows]
        r = _bulk(client, v.endpoint, ids, csrf)
        body = r.get_data(as_text=True)
        db.session.expire_all()
        left = [i for i in ids if db.session.get(v.model, i) is not None]
        if r.status_code != 200 or "2 records were successfully deleted" not in body or left:
            problems.append((v.endpoint, r.status_code, left))
    assert problems == [], problems


def test_no_owner_admin_view_uses_fast_mass_delete(app):
    # fast_mass_delete=True sends one DELETE query and skips delete_model, so a view's
    # on_model_delete guard (portfolio transactions, workspaces, users) would never run
    def subclasses(cls):
        for sub in cls.__subclasses__():
            yield sub
            yield from subclasses(sub)

    classes = [OwnerModelView, *subclasses(OwnerModelView)]
    assert len(classes) > 10   # the admin modules are imported by the app factory
    assert [c.__name__ for c in classes if getattr(c, "fast_mass_delete", False)] == []
    admin = app.extensions["admin"][0]
    assert [v.endpoint for v in admin._views
            if isinstance(v, OwnerModelView) and getattr(v, "fast_mass_delete", False)] == []


def test_bulk_delete_non_numeric_rowid_is_refused_not_500(app, client, db, login, owner):
    from platform_app.apps.demo.models import Greeting
    g = Greeting(name="keep", message="me")
    db.session.add(g)
    db.session.commit()
    login(owner)
    csrf = _csrf(client, "admin_greetings")
    for bad in (["abc"], [str(g.id), "abc"], ["1.5"], [""]):
        r = _bulk(client, "admin_greetings", bad, csrf)
        assert r.status_code == 200, bad
        assert "not a valid record id" in r.get_data(as_text=True), bad
        db.session.expire_all()
        assert db.session.get(Greeting, g.id) is not None, bad   # nothing deleted when any id is bad
    # the same holds on a view with its own delete guard (portfolio transactions)
    csrf = _csrf(client, "admin_pf_transactions")
    r = _bulk(client, "admin_pf_transactions", ["abc"], csrf)
    assert r.status_code == 200 and "not a valid record id" in r.get_data(as_text=True)


def test_bulk_delete_still_needs_owner_and_csrf(app, client, db, login, owner, member):
    from platform_app.apps.demo.models import Greeting
    g = Greeting(name="keep", message="me")
    db.session.add(g)
    db.session.commit()
    login(owner)
    csrf = _csrf(client, "admin_greetings")
    r = client.post("/admin/admin_greetings/action/", data={"action": "delete", "rowid": [str(g.id)]},
                    follow_redirects=True)
    assert r.status_code == 200
    db.session.expire_all()
    assert db.session.get(Greeting, g.id) is not None   # no CSRF token, nothing deleted
    client.post("/logout")
    login(member)
    r = _bulk(client, "admin_greetings", [g.id], csrf)
    assert r.status_code == 403
    db.session.expire_all()
    assert db.session.get(Greeting, g.id) is not None
