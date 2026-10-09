"""C8 acceptance (report Phase 8): one real week planned and shopped from the app.

Everything goes through the pages a member uses: import the FoodData Central file, build the
recipe library with ingredients in grams, note what is at home, let the plan helper fill the
week within a calorie range and without an excluded food, save the shopping list and check off
every item. The test then recomputes the list on its own from the plan entries (grams x servings
/ recipe servings, summed per food, minus the pantry) and compares."""
import io
import re
from collections import defaultdict
from datetime import date, timedelta

import pytest

from platform_app.apps.meals.models.food import Food
from platform_app.apps.meals.models.pantry_item import PantryItem
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.apps.meals.models.shopping_list import ShoppingItem, ShoppingList
from platform_app.core.extensions import db as _db

from ._c8 import LIBRARY, OATS, OLIVE_OIL, fixture_text

MONDAY = date(2026, 10, 12)
KCAL_MIN, KCAL_MAX = 1500, 1900


def _food(fdc_id):
    return _db.session.execute(_db.select(Food).filter_by(fdc_id=fdc_id)).scalar_one()


def test_one_week_planned_and_shopped_from_the_app(client, db, login, member):
    login(member)
    # 1. foods from the FDC file (no network)
    r = client.post("/meals/foods/import", data={"file": (io.BytesIO(fixture_text().encode()), "sr_legacy.json")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert "Imported 33 new" in r.get_data(as_text=True)

    # 2. the recipe library, ingredients by kitchen unit (converted with FDC portions) or grams
    for name, servings, rows, tags in LIBRARY:
        client.post("/meals/recipes", data={"name": name, "servings": servings, "tags": tags})
        rid = _db.session.execute(_db.select(Recipe.id).filter_by(name=name)).scalar_one()
        for fdc_id, qty, unit in rows:
            form = {"food_id": _food(fdc_id).id, **({"grams": qty} if unit == "g" else {"quantity": qty, "unit": unit})}
            resp = client.post(f"/meals/recipes/{rid}/ingredients", data=form, follow_redirects=True)
            assert "Added" in resp.get_data(as_text=True), (name, fdc_id, unit)
        detail = client.get(f"/meals/recipes/{rid}").get_data(as_text=True)
        assert 'data-detail-nutrition="complete"' in detail

    # 3. what is at home
    client.post("/meals/foods/pantry", data={"food_id": _food(OATS).id, "grams": "500"})
    client.post("/meals/foods/pantry", data={"food_id": _food(OLIVE_OIL).id, "quantity": "2", "unit": "tbsp"})
    pantry = {p.food_id: p.grams for p in _db.session.execute(_db.select(PantryItem)).scalars()}
    assert pantry[_food(OLIVE_OIL).id] == pytest.approx(27.0)

    # 4. the plan helper fills the week: 1500 to 1900 kcal a day, no peanut
    form = {"week": MONDAY.isoformat(), "kcal_min": KCAL_MIN, "kcal_max": KCAL_MAX, "people": 1,
            "max_portions": 2, "exclusions": "peanut", "meal_breakfast": "1", "meal_lunch": "1",
            "meal_dinner": "1", "action": "apply"}
    week = client.post("/meals/plan/suggest", data=form, follow_redirects=True).get_data(as_text=True)
    assert "Planned 21 meal(s)" in week and week.count('data-in-range="yes"') == 7
    entries = _db.session.execute(_db.select(PlanEntry)).scalars().all()
    assert len(entries) == 21 and {e.day for e in entries} == {MONDAY + timedelta(days=i) for i in range(7)}
    assert not any("peanut" in e.recipe.name.lower() for e in entries)
    day_kcal = re.findall(r'data-day="([\d-]+)" data-in-range="yes">.*?<b>(\d+)</b>', week, re.S)
    assert len(day_kcal) == 7 and all(KCAL_MIN <= int(k) <= KCAL_MAX for _d, k in day_kcal), day_kcal

    # 5. save the shopping list and check it against our own sum
    client.post("/meals/shopping/build", data={"week": MONDAY.isoformat()})
    sl = _db.session.execute(_db.select(ShoppingList)).scalar_one()
    expected = defaultdict(float)
    for e in entries:
        for ing in e.recipe.ingredient_rows:
            expected[ing.food_id] += ing.grams * e.servings / e.recipe.servings
    assert {i.food_id for i in sl.items} == set(expected)
    for item in sl.items:
        have = min(pantry.get(item.food_id, 0.0), expected[item.food_id])
        assert item.needed_grams == pytest.approx(expected[item.food_id])
        assert item.pantry_grams == pytest.approx(have)
        assert item.buy_grams == pytest.approx(expected[item.food_id] - have)
    page = client.get(f"/meals/shopping?week={MONDAY.isoformat()}").get_data(as_text=True)
    to_buy = [i for i in sl.items if i.buy_grams > 0.05]
    assert f"0 of {len(to_buy)} checked off" in page and "data-shop-section=\"produce\"" in page

    # 6. shop: check off every item
    for item in to_buy:
        client.post(f"/meals/shopping/items/{item.id}/check", data={"checked": "1"})
    page = client.get(f"/meals/shopping?week={MONDAY.isoformat()}").get_data(as_text=True)
    assert f"{len(to_buy)} of {len(to_buy)} checked off" in page and 'data-checked="no"' not in page
    assert all(i.checked and i.checked_at for i in _db.session.execute(_db.select(ShoppingItem)).scalars()
               if i.buy_grams > 0.05)
