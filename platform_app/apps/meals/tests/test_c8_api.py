"""C8 API: foods (import, section, delete guard, live lookup off), recipe ingredients and
nutrition, pantry, the week view and plan helper, and the shopping list with check-off. Roles,
scoped tokens and workspace isolation follow the other apps."""
import pytest

from platform_app.apps.meals.models.food import Food
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.core.extensions import db as _db

from ._c8 import LENTILS, ONION, OATS, SOUP, add_library, add_recipe, fixture_text, load_foods

WEEK = "2026-10-14"           # a Wednesday: the week of Monday 2026-10-12


def test_import_list_patch_and_delete_guard(client, db, member, admin_user, token_for):
    h = token_for(member)
    r = client.post("/api/v1/foods/import", data=fixture_text(), headers={**h, "Content-Type": "application/json"})
    assert r.status_code == 200 and r.json["created"] == 33
    foods = client.get("/api/v1/foods?q=lentil", headers=h).json
    assert [f["fdc_id"] for f in foods] == [LENTILS, 174284][:len(foods)] and foods[0]["portions"]
    lentils = foods[0]
    assert {n["number"]: n["amount"] for n in lentils["nutrients"]}["208"] == 352.0
    r = client.patch(f"/api/v1/foods/{lentils['id']}", json={"store_section": "bulk"}, headers=h)
    assert r.status_code == 422
    r = client.patch(f"/api/v1/foods/{lentils['id']}", json={"store_section": "frozen"}, headers=h)
    assert r.status_code == 200 and r.json["store_section"] == "frozen"
    assert client.delete(f"/api/v1/foods/{lentils['id']}", headers=h).status_code == 403     # member
    add_recipe(*SOUP)
    ha = token_for(admin_user)
    r = client.delete(f"/api/v1/foods/{lentils['id']}", headers=ha)
    assert r.status_code == 409 and "used by 1 recipe ingredient" in r.get_data(as_text=True)
    unused = _db.session.execute(_db.select(Food).filter_by(fdc_id=OATS)).scalar_one()
    assert client.delete(f"/api/v1/foods/{unused.id}", headers=ha).status_code == 204


def test_import_caps_and_bad_json_are_400(client, db, member, token_for):
    from platform_app.apps.meals import fdc
    h = token_for(member)
    big = b"[" + b" " * fdc.MAX_UPLOAD_BYTES + b"]"
    assert client.post("/api/v1/foods/import", data=big, headers=h).status_code == 400
    r = client.post("/api/v1/foods/import", data=b'{"x": 1}', headers=h)
    assert r.status_code == 400 and "not FoodData Central" in r.get_data(as_text=True)
    assert client.post("/api/v1/foods/import", headers=h).status_code == 400


def test_live_lookup_is_off_by_default(client, db, member, token_for):
    r = client.post("/api/v1/foods/lookup", json={"fdc_id": 171583}, headers=token_for(member))
    assert r.status_code == 409 and "Live FDC lookup is off" in r.get_data(as_text=True)


def test_ingredients_and_nutrition(client, db, member, viewer, admin_user, token_for):
    foods = load_foods()
    h = token_for(member)
    rid = client.post("/api/v1/recipes", json={"name": "API soup", "servings": 4}, headers=h).json["id"]
    url = f"/api/v1/recipes/{rid}/ingredients"
    ok = [client.post(url, json={"food_id": foods[LENTILS].id, "quantity": 2, "unit": "cups"}, headers=h),
          client.post(url, json={"food_id": foods[ONION].id, "grams": 110}, headers=h)]
    assert [r.status_code for r in ok] == [201, 201]
    assert ok[0].json["grams"] == 384.0 and ok[0].json["unit"] == "cup" and ok[0].json["food"] == "Lentils, raw"
    bad = client.post(url, json={"food_id": foods[LENTILS].id, "quantity": 1, "unit": "clove"}, headers=h)
    assert bad.status_code == 422 and "enter the amount in grams" in bad.get_data(as_text=True)
    assert client.post(url, json={"food_id": foods[LENTILS].id}, headers=h).status_code == 422
    n = client.get(f"/api/v1/recipes/{rid}/nutrition", headers=token_for(viewer)).json
    assert n["totals"]["208"] == pytest.approx(1351.68 + 44.0) and n["per_serving"]["208"] == pytest.approx(348.92)
    assert n["units"]["307"] == "mg" and n["complete"] is True
    detail = client.get(f"/api/v1/recipes/{rid}/detail", headers=token_for(viewer)).json
    assert detail["nutrition"]["per_serving"]["208"] == pytest.approx(348.92)
    assert [i["grams"] for i in detail["ingredient_rows"]] == [384.0, 110.0]
    iid = ok[1].json["id"]
    assert client.delete(f"{url}/{iid}", headers=h).status_code == 403                          # member
    assert client.delete(f"{url}/{iid}", headers=token_for(admin_user)).status_code == 204
    assert len(client.get(url, headers=h).json) == 1


def test_pantry(client, db, member, token_for):
    foods = load_foods()
    h = token_for(member)
    r = client.post("/api/v1/pantry", json={"food_id": foods[OATS].id, "quantity": 2, "unit": "cup"}, headers=h)
    assert r.status_code == 200 and r.json["grams"] == 162.0
    r = client.post("/api/v1/pantry", json={"food_id": foods[OATS].id, "grams": 500}, headers=h)
    assert r.json["grams"] == 500.0 and len(client.get("/api/v1/pantry", headers=h).json) == 1
    assert client.post("/api/v1/pantry", json={"food_id": 999999, "grams": 5}, headers=h).status_code == 422
    assert client.post("/api/v1/pantry", json={"food_id": foods[OATS].id, "grams": 10 ** 6},
                       headers=h).status_code == 422


def test_plan_helper_week_and_shopping_end_to_end(client, db, member, viewer, token_for):
    add_library()
    h = token_for(member)
    body = {"week": WEEK, "kcal_min": 1500, "kcal_max": 1800, "exclusions": ["peanut"]}
    dry = client.post("/api/v1/meal-plan/suggest", json=body, headers=h).json
    assert dry["ok"] and dry["applied"] == 0 and _db.session.execute(_db.select(PlanEntry)).first() is None
    r = client.post("/api/v1/meal-plan/suggest", json={**body, "apply": True}, headers=h).json
    assert r["applied"] == 21 and all("peanut" not in s["name"] for s in r["slots"])
    week = client.get(f"/api/v1/meal-plan/week?week={WEEK}", headers=token_for(viewer)).json
    assert week["week_start"] == "2026-10-12" and week["targets"]["kcal_min"] == 1500
    assert all(d["in_range"] for d in week["days"]) and sum(len(d["entries"]) for d in week["days"]) == 21

    shop = client.get(f"/api/v1/shopping?week={WEEK}", headers=h).json
    assert shop["saved"] is None and shop["planned"] == 21 and shop["computed"]
    built = client.post("/api/v1/shopping/build", json={"week": WEEK}, headers=h).json
    items = built["saved"]["items"]
    assert len(items) == len(shop["computed"]) and built["saved"]["stale"] is False
    for item in items:
        r = client.patch(f"/api/v1/shopping/items/{item['id']}", json={"checked": True}, headers=h)
        assert r.status_code == 200 and r.json["checked"] is True
    final = client.get(f"/api/v1/shopping?week={WEEK}", headers=h).json
    assert all(i["checked"] for i in final["saved"]["items"])


def test_planned_weeks_list(client, db, member, viewer, make_workspace, scoped_token, token_for):
    from datetime import date

    from platform_app.apps.meals import week_start
    from platform_app.apps.meals.models.recipe import Recipe
    add_library()
    h = token_for(member)
    empty = client.get("/api/v1/meal-plan", headers=token_for(viewer)).json
    assert empty["weeks"] == [] and empty["total"] == 0
    with client.application.test_request_context():
        assert empty["this_week"] == week_start().isoformat()
    body = {"week": WEEK, "kcal_min": 1500, "kcal_max": 1800, "apply": True}
    assert client.post("/api/v1/meal-plan/suggest", json=body, headers=h).json["applied"] == 21
    recipe_id = client.get("/api/v1/recipes", headers=h).json[0]["id"]
    for day in ("2026-10-05", "2026-10-07"):           # two dinners the week before, no targets
        r = client.post("/api/v1/plan-entries", json={"recipe_id": recipe_id, "day": day, "meal": "dinner"},
                        headers=h)
        assert r.status_code == 201, r.json
    # another workspace's plan never shows up here
    other = make_workspace("weeks-other")
    theirs = Recipe(workspace_id=other.id, name="Their stew")
    _db.session.add_all([theirs, PlanEntry(workspace_id=other.id, recipe=theirs, day=date(2026, 9, 28), meal="lunch")])
    _db.session.commit()

    r = client.get("/api/v1/meal-plan", headers=token_for(viewer))
    assert r.status_code == 200 and r.json["total"] == 2
    newest, older = r.json["weeks"]
    assert newest == {"week_start": "2026-10-12", "entries": 21, "days_planned": 7,
                      "targets": {"kcal_min": 1500.0, "kcal_max": 1800.0, "people": 1, "exclusions": [],
                                  "meals": "breakfast, lunch, dinner"}}
    assert older == {"week_start": "2026-10-05", "entries": 2, "days_planned": 2, "targets": None}
    assert [w["week_start"] for w in client.get("/api/v1/meal-plan?limit=1", headers=h).json["weeks"]] \
        == ["2026-10-12"]
    assert client.get("/api/v1/meal-plan?limit=0", headers=h).status_code == 422
    assert client.get("/api/v1/meal-plan", headers=scoped_token(["plan_entries:read"])).status_code == 200
    assert client.get("/api/v1/meal-plan", headers=scoped_token(["shopping:read"])).status_code == 403
    assert client.get("/api/v1/meal-plan").status_code == 401
    assert "/api/v1/meal-plan" in client.get("/openapi.json").json["paths"]


def test_suggest_validation(client, db, member, token_for):
    h = token_for(member)
    assert client.post("/api/v1/meal-plan/suggest", json={"kcal_min": 2000, "kcal_max": 1000},
                       headers=h).status_code == 422
    assert client.post("/api/v1/meal-plan/suggest", json={"kcal_min": 1000, "kcal_max": 2000, "meals": ["brunch"]},
                       headers=h).status_code == 422


def test_roles_scopes_and_isolation(client, db, viewer, member, scoped_token, make_workspace, token_for):
    foods = load_foods()
    hv = token_for(viewer)
    assert client.post("/api/v1/pantry", json={"food_id": foods[OATS].id, "grams": 1}, headers=hv).status_code == 403
    assert client.post("/api/v1/shopping/build", json={}, headers=hv).status_code == 403
    read_only = scoped_token(["foods:read"], ceiling="member")
    assert client.get("/api/v1/foods", headers=read_only).status_code == 200
    assert client.get("/api/v1/pantry", headers=read_only).status_code == 403
    assert client.post("/api/v1/foods/import", data=fixture_text(), headers=read_only).status_code == 403
    bot = scoped_token(["shopping:read", "shopping:write"], ceiling="member")
    assert client.post("/api/v1/shopping/build", json={}, headers=bot).status_code == 200
    # another workspace's rows are invisible and cannot be referenced
    other = make_workspace("api-other")
    theirs = load_foods(other.id)[OATS]
    h = token_for(member)
    assert client.get(f"/api/v1/foods/{theirs.id}", headers=h).status_code == 404
    assert client.post("/api/v1/pantry", json={"food_id": theirs.id, "grams": 5}, headers=h).status_code == 422
    rid = client.post("/api/v1/recipes", json={"name": "Mine"}, headers=h).json["id"]
    r = client.post(f"/api/v1/recipes/{rid}/ingredients", json={"food_id": theirs.id, "grams": 5}, headers=h)
    assert r.status_code == 422 and "not found in this workspace" in r.get_data(as_text=True)
    assert len(client.get("/api/v1/foods", headers=h).json) == 33
