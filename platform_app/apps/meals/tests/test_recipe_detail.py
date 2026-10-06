"""Recipe detail page and API (P4.5): ingredients, plan entries, shopping/week links."""
from datetime import date, timedelta

from platform_app.apps.meals.detail import recipe_detail
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.core.testing import make_row


def _recipe(**kw):
    kw.setdefault("name", "Detail Chili (fake)")
    kw.setdefault("servings", 4)
    kw.setdefault("ingredients", "1 lb beans\n2 cups rice\n")
    return make_row(Recipe, **kw)


def _entry(recipe, **kw):
    kw.setdefault("day", date.today())
    kw.setdefault("meal", "dinner")
    return make_row(PlanEntry, recipe_id=recipe.id, **kw)


def test_recipe_detail_parses_ingredients_and_entries(app):
    r = _recipe()
    e = _entry(r, servings=8)
    d = recipe_detail(r)
    assert d["recipe"].id == r.id
    assert d["ingredients"] == ["1 lb beans", "2 cups rice"]
    assert e in d["plan_entries"]


def test_recipe_detail_empty_ingredients(app):
    r = _recipe(ingredients=None)
    assert recipe_detail(r)["ingredients"] == []


def test_detail_page_shows_ingredients_plan_and_links(client, login, viewer):
    r = _recipe(instructions="Simmer 20 min.")
    _entry(r, day=date.today(), meal="lunch")
    login(viewer)
    resp = client.get(f"/meals/recipes/{r.id}")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert f'data-recipe-detail="{r.id}"' in html
    assert "data-detail-ingredients" in html and html.count('data-row="ingredient"') == 2
    assert "1 lb beans" in html and "Simmer 20 min." in html
    assert "data-detail-plan" in html and 'data-row="plan-entry"' in html
    assert 'data-shopping-link' in html and "/meals/shopping" in html
    assert "/meals/" in html


def test_home_links_to_recipe_detail(client, login, viewer):
    r = _recipe(name="Link Soup")
    login(viewer)
    html = client.get("/meals/").get_data(as_text=True)
    assert f'href="/meals/recipes/{r.id}"' in html


def test_other_workspace_is_404(client, login, viewer, make_workspace, scoped_token):
    other = make_workspace("other-ws")
    r = _recipe(workspace_id=other.id, name="Theirs")
    login(viewer)
    assert client.get(f"/meals/recipes/{r.id}").status_code == 404
    assert client.get(f"/api/v1/recipes/{r.id}/detail",
                      headers=scoped_token(["recipes:read"])).status_code == 404


def test_other_workspace_plan_entries_stay_hidden(client, login, viewer, make_workspace):
    other = make_workspace("other-ws")
    r = _recipe()
    _entry(r, day=date.today(), meal="dinner")  # mine
    # another workspace cannot point at our recipe easily via FK same recipe_id across ws -
    # create their own recipe+entry and ensure our detail only shows our entries
    theirs = _recipe(workspace_id=other.id, name="Other chili", ingredients="x")
    _entry(theirs, workspace_id=other.id, day=date.today() - timedelta(days=1), meal="breakfast")
    login(viewer)
    html = client.get(f"/meals/recipes/{r.id}").get_data(as_text=True)
    assert "breakfast" not in html or html.count('data-row="plan-entry"') == 1
    assert "Other chili" not in html


def test_auth_required(client, login, make_user):
    r = _recipe()
    resp = client.get(f"/meals/recipes/{r.id}")
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]
    assert client.get(f"/api/v1/recipes/{r.id}/detail").status_code == 401
    login(make_user("nobody@test.local", None))
    assert client.get(f"/meals/recipes/{r.id}").status_code == 403


def test_disabled_app_detail_is_404(app_with):
    on = app_with("meals")
    r = _recipe()
    on.login(on.user("viewer-on@test.local", "viewer"))
    assert on.client.get(f"/meals/recipes/{r.id}").status_code == 200
    off = app_with("demo")
    r2 = _recipe(name="Off")
    off.login(off.user("owner-off@test.local", "owner"))
    assert off.client.get(f"/meals/recipes/{r2.id}").status_code == 404
    assert off.client.get(f"/api/v1/recipes/{r2.id}/detail").status_code == 404


def test_api_detail_with_scoped_token(client, scoped_token):
    r = _recipe()
    _entry(r)
    resp = client.get(f"/api/v1/recipes/{r.id}/detail",
                      headers=scoped_token(["recipes:read"], ceiling="viewer"))
    assert resp.status_code == 200, resp.json
    j = resp.json
    assert j["recipe"]["id"] == r.id
    assert j["ingredients"] == ["1 lb beans", "2 cups rice"]
    assert len(j["plan_entries"]) == 1 and j["plan_entries"][0]["meal"] == "dinner"


def test_api_detail_needs_recipes_read(client, scoped_token):
    r = _recipe()
    url = f"/api/v1/recipes/{r.id}/detail"
    assert client.get(url, headers=scoped_token(["properties:read"])).status_code == 403
    assert client.get(url, headers=scoped_token(["recipes:read"])).status_code == 200
