"""C8 Lows: finite FDC numbers, list-view query shape, pantry delete role, admin floats and food pick."""
import json

import pytest
from sqlalchemy import event

from platform_app.apps.meals import fdc
from platform_app.apps.meals.models.food import Food
from platform_app.apps.meals.models.pantry_item import PantryItem
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.apps.meals.models.recipe_ingredient import RecipeIngredient
from platform_app.core.extensions import db as _db
from platform_app.core.numbers import Finite
from platform_app.core.testing import BAD_NUMBERS

from ._c8 import OATS, load_foods


def _ws():
    from platform_app.core.workspaces import ensure_default_workspace
    return ensure_default_workspace().id


def _statements(fn):
    engine = _db.engine
    count = {"n": 0}

    def before(*_args, **_kwargs):
        count["n"] += 1

    event.listen(engine, "before_cursor_execute", before)
    try:
        fn()
    finally:
        event.remove(engine, "before_cursor_execute", before)
    return count["n"]


def _food_record(fdc_id, amount, *, gram_weight=100.0):
    return {
        "fdcId": fdc_id,
        "description": f"Bad nutrient {fdc_id} (fake)",
        "dataType": "SR Legacy",
        "foodNutrients": [{
            "nutrient": {"id": 1008, "number": "208", "name": "Energy", "unitName": "kcal"},
            "amount": amount,
        }],
        "foodPortions": [{"measureUnit": {"name": "cup"}, "modifier": "", "amount": 1, "gramWeight": gram_weight}],
    }


@pytest.mark.parametrize("bad", BAD_NUMBERS)
def test_fdc_skips_non_finite_and_negative_nutrient_amounts(app, db, bad):
    """nan, inf, overflow, blank and non-numbers never become a stored nutrient amount."""
    result = fdc.load_fdc_json(json.dumps(_food_record(880001, bad)), _ws())
    food = _db.session.execute(_db.select(Food).filter_by(fdc_id=880001)).scalar()
    assert result["errors"] == []
    assert food is not None
    assert food.per_100g() == {}


def test_fdc_skips_negative_nutrient_and_portion(app, db):
    result = fdc.load_fdc_json(json.dumps(_food_record(880002, -5, gram_weight=-3)), _ws())
    food = _db.session.execute(_db.select(Food).filter_by(fdc_id=880002)).scalar_one()
    assert result["created"] == 1
    assert food.per_100g() == {}
    assert food.portions == []


def test_fdc_json_refuses_nan_and_infinity_tokens(app, db):
    text = '{"fdcId": 1, "description": "X", "foodNutrients": [{"amount": NaN}]}'
    with pytest.raises(fdc.FdcFormatError):
        fdc.load_fdc_json(text, _ws())
    text = '{"fdcId": 1, "description": "X", "foodNutrients": [{"amount": Infinity}]}'
    with pytest.raises(fdc.FdcFormatError):
        fdc.load_fdc_json(text, _ws())


def test_food_list_does_not_query_nutrients_per_row(app, db, client, login, viewer):
    load_foods()
    login(viewer)
    _db.session.expire_all()
    n = _statements(lambda: client.get("/meals/foods/"))
    # 33 foods: one selectinload for nutrients, not one query each.
    assert n < 33, n


def test_pantry_api_delete_is_member_and_hides_other_workspaces(client, db, viewer, member, make_workspace, token_for):
    foods = load_foods()
    h = token_for(member)
    created = client.post("/api/v1/pantry", json={"food_id": foods[OATS].id, "grams": 10}, headers=h)
    assert created.status_code == 200
    item_id = created.json["id"]
    assert client.delete(f"/api/v1/pantry/{item_id}", headers=token_for(viewer)).status_code == 403
    assert client.delete(f"/api/v1/pantry/{item_id}", headers=h).status_code == 204
    assert _db.session.get(PantryItem, item_id) is None
    other = make_workspace("pantry-other")
    theirs = PantryItem(workspace_id=other.id, food=Food(
        workspace_id=other.id, fdc_id=770001, description="Their oats (fake)", store_section="pantry"), grams=4)
    _db.session.add(theirs)
    _db.session.commit()
    assert client.delete(f"/api/v1/pantry/{theirs.id}", headers=h).status_code == 404
    assert _db.session.get(PantryItem, theirs.id) is not None


def _csrf(client, url):
    import re
    page = client.get(url).get_data(as_text=True)
    return re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', page).group(1), page


def test_meal_plan_admin_float_fields_carry_finite(app):
    admin = app.extensions["admin"][0]
    view = next(v for v in admin._views if v.endpoint == "admin_meal_plans")
    form = view.scaffold_form()
    for name in ("kcal_min", "kcal_max"):
        field = getattr(form, name)
        assert any(isinstance(v, Finite) for v in field.kwargs.get("validators", [])), name


@pytest.mark.parametrize("bad", ["nan", "inf", "1e400"])
def test_meal_plan_admin_refuses_non_finite_calories(client, db, login, owner, bad):
    from datetime import date

    from platform_app.apps.meals.models.meal_plan import MealPlan
    from platform_app.core.workspaces import ensure_default_workspace
    login(owner)
    url = "/admin/admin_meal_plans/new/"
    token, page = _csrf(client, url)
    assert 'name="kcal_min"' in page and 'name="kcal_max"' in page
    resp = client.post(url, data={
        "csrf_token": token, "week_start": "2026-10-05", "kcal_min": bad, "kcal_max": "2200",
        "people": "1", "workspace": str(ensure_default_workspace().id),
    }, follow_redirects=True)
    assert resp.status_code == 200
    assert "must be a finite number" in resp.get_data(as_text=True)
    assert _db.session.execute(_db.select(MealPlan).where(MealPlan.week_start == date(2026, 10, 5))).scalar() is None


def test_admin_food_pick_cannot_use_another_workspace(client, db, login, owner, make_workspace):
    from platform_app.core.workspaces import ensure_default_workspace
    mine = ensure_default_workspace()
    other = make_workspace("admin-food-other")
    own = Food(workspace_id=mine.id, fdc_id=660001, description="Own lentils (fake)", store_section="pantry")
    theirs = Food(workspace_id=other.id, fdc_id=660002, description="Other lentils (fake)", store_section="pantry")
    recipe = Recipe(workspace_id=mine.id, name="Own soup (fake)", servings=2)
    _db.session.add_all([own, theirs, recipe])
    _db.session.commit()
    ing = RecipeIngredient(workspace_id=mine.id, recipe=recipe, food=own, grams=10)
    _db.session.add(ing)
    _db.session.commit()
    login(owner)
    _token, page = _csrf(client, f"/admin/admin_meal_recipe_ingredients/edit/?id={ing.id}")
    assert "Own lentils (fake)" in page
    assert "Other lentils (fake)" not in page
    new = "/admin/admin_meal_recipe_ingredients/new/"
    token, _page = _csrf(client, new)
    resp = client.post(new, data={
        "csrf_token": token, "recipe": str(recipe.id), "food": str(theirs.id),
        "grams": "12", "position": "0", "workspace": str(mine.id),
    }, follow_redirects=True)
    assert resp.status_code == 200
    assert "same workspace" in resp.get_data(as_text=True).lower()
    assert _db.session.execute(_db.select(_db.func.count(RecipeIngredient.id))).scalar() == 1
