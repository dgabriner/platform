"""Shared UI helpers: CSRF meta, HTMX asset, macros, fake series seed, role gating."""
from platform_app.core.data.fake_seed import FAKE_SERIES, ensure_fake_series


def test_base_layout_serves_htmx_and_csrf_meta(client, login, viewer):
    login(viewer)
    html = client.get("/commodities/").data.decode()
    assert 'name="csrf-token"' in html
    assert "vendor/htmx.min.js" in html
    assert "js/ui.js" in html


def test_viewer_cannot_post_commodity_form(client, login, viewer):
    login(viewer)
    r = client.post("/commodities/", data={"name": "X", "category": "y", "unit": "z"})
    assert r.status_code == 403


def test_member_can_add_commodity_via_form(client, login, member):
    login(member)
    r = client.post("/commodities/", data={
        "name": "Form Wheat", "category": "grains", "unit": "bushel", "watching": "1",
    }, follow_redirects=True)
    assert r.status_code == 200
    assert "Form Wheat" in r.data.decode()
    assert 'data-row="commodity"' in r.data.decode()


def test_member_can_delete_commodity_via_form(client, login, member, db):
    from platform_app.core.testing import make_row
    from platform_app.apps.commodities.models.commodity import Commodity
    row = make_row(Commodity, name="Delete Me")
    login(member)
    r = client.post(f"/commodities/{row.id}/delete", follow_redirects=True)
    assert r.status_code == 200
    assert db.session.get(Commodity, row.id) is None


def test_fake_series_seed_is_idempotent_and_offline(db):
    a = ensure_fake_series(commit=True)
    b = ensure_fake_series(commit=True)
    assert len(a) == len(FAKE_SERIES) == len(b)
    from platform_app.core.models import Observation, Series
    assert db.session.execute(db.select(db.func.count(Series.id)).where(Series.source == "fake")).scalar() == len(FAKE_SERIES)
    n = db.session.execute(db.select(db.func.count(Observation.id))).scalar()
    assert n >= 60  # at least one series' worth


def test_meals_add_plan_entry_via_form(client, login, member, db):
    from platform_app.core.testing import make_row
    from platform_app.apps.meals.models.recipe import Recipe
    from platform_app.apps.meals import week_start
    recipe = make_row(Recipe, name="Soup for Plan")
    day = week_start()
    login(member)
    r = client.post("/meals/plan-entries", data={
        "recipe_id": str(recipe.id), "day": day.isoformat(), "meal": "dinner",
    }, follow_redirects=True)
    assert r.status_code == 200
    assert "Soup for Plan" in r.data.decode()


def test_projects_toggle_task_done(client, login, member, db):
    from platform_app.core.testing import make_row
    from platform_app.apps.projects.models.project import Project
    from platform_app.apps.projects.models.task import Task
    p = make_row(Project, name="Toggle Project")
    t = make_row(Task, title="Toggle Task", project_id=p.id, status="todo")
    login(member)
    r = client.post(f"/projects/tasks/{t.id}/toggle", follow_redirects=True)
    assert r.status_code == 200
    db.session.refresh(t)
    assert t.status == "done"


def test_realestate_map_falls_back_without_style(client, login, viewer, app):
    login(viewer)
    html = client.get("/realestate/").data.decode()
    assert "Map off" in html or "table" in html.lower()
    assert "maplibre-gl.js" not in html  # no style configured => no map script
