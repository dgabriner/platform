"""C8 acceptance (c): a week plan produces a shopping list that sums grams across recipes,
subtracts the pantry, and can be checked off (kept across a rebuild unless the amount grows)."""
from datetime import date, timedelta

import pytest

from platform_app.apps.meals.models.pantry_item import PantryItem
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.apps.meals.models.shopping_list import ShoppingItem, ShoppingList
from platform_app.apps.meals.shopping import build_list, compute_shopping, grouped, is_stale, set_checked
from platform_app.core.extensions import db as _db

from ._c8 import BANANA, CHIA, CUMIN, LENTILS, MILK, OATS, ONION, BROTH, OATS_RECIPE, SOUP, add_recipe, load_foods

MONDAY = date(2026, 10, 12)


def _ws():
    from platform_app.core.workspaces import ensure_default_workspace
    return ensure_default_workspace().id


def _plan(recipe, day_offset, meal, servings):
    _db.session.add(PlanEntry(workspace_id=_ws(), recipe_id=recipe.id, day=MONDAY + timedelta(days=day_offset),
                              meal=meal, servings=servings))
    _db.session.commit()


def _setup():
    foods = load_foods()
    soup = add_recipe(*SOUP, foods=foods)                # 4 servings: lentils 384, onion 110, broth 884, cumin 2.1
    oats = add_recipe(*OATS_RECIPE, foods=foods)         # 2 servings: oats 81, milk 244, chia 28.35, banana 118
    onion_oats = add_recipe("Test savory oats", 1, [(OATS, 40, "g"), (ONION, 55, "g")], foods=foods)
    _plan(soup, 0, "dinner", 4)          # whole pot: scale 1
    _plan(soup, 2, "lunch", 2)           # half pot: scale 0.5
    _plan(oats, 1, "breakfast", 1)       # one of two servings: scale 0.5
    _plan(onion_oats, 3, "lunch", 2)     # double: scale 2
    _plan(soup, 7, "dinner", 4)          # next week: not on this list
    return foods


def test_list_sums_grams_across_recipes_and_scales_by_servings(app, db):
    foods = _setup()
    out = compute_shopping(_ws(), MONDAY)
    items = {i["food_id"]: i for i in out["items"]}
    assert out["planned"] == 4
    assert items[foods[LENTILS].id]["needed_grams"] == pytest.approx(384 * 1.5)          # 576
    assert items[foods[ONION].id]["needed_grams"] == pytest.approx(110 * 1.5 + 55 * 2)   # 275 across two recipes
    assert items[foods[OATS].id]["needed_grams"] == pytest.approx(81 * 0.5 + 40 * 2)     # 120.5 across two recipes
    assert items[foods[BROTH].id]["needed_grams"] == pytest.approx(884 * 1.5)
    assert items[foods[CUMIN].id]["needed_grams"] == pytest.approx(2.1 * 1.5)
    assert items[foods[MILK].id]["needed_grams"] == pytest.approx(122.0)
    assert items[foods[CHIA].id]["needed_grams"] == pytest.approx(28.349523125 / 2)
    assert items[foods[BANANA].id]["needed_grams"] == pytest.approx(59.0)
    assert items[foods[ONION].id]["from"] == ["Test lentil soup", "Test savory oats"]
    assert len(items) == 8 and all(i["pantry_grams"] == 0 for i in items.values())
    # grouped by store section in store order
    assert [s for s, _rows in grouped(out["items"])] == ["produce", "dairy", "pantry"]


def test_pantry_is_subtracted_never_below_zero(app, db):
    foods = _setup()
    _db.session.add_all([PantryItem(workspace_id=_ws(), food_id=foods[LENTILS].id, grams=500.0),
                         PantryItem(workspace_id=_ws(), food_id=foods[CUMIN].id, grams=100.0)])
    _db.session.commit()
    items = {i["food_id"]: i for i in compute_shopping(_ws(), MONDAY)["items"]}
    lentils, cumin = items[foods[LENTILS].id], items[foods[CUMIN].id]
    assert (lentils["needed_grams"], lentils["pantry_grams"], lentils["buy_grams"]) == \
        pytest.approx((576.0, 500.0, 76.0))
    assert cumin["pantry_grams"] == pytest.approx(3.15) and cumin["buy_grams"] == 0.0   # covered


def test_saved_list_checks_off_and_survives_a_rebuild(app, db):
    foods = _setup()
    sl = build_list(_ws(), MONDAY)
    _db.session.commit()
    assert len(sl.items) == 8 and not any(i.checked for i in sl.items)
    by_food = {i.food_id: i for i in sl.items}
    set_checked(by_food[foods[LENTILS].id], True)
    set_checked(by_food[foods[ONION].id], True)
    _db.session.commit()
    assert by_food[foods[LENTILS].id].checked_at is not None
    assert not is_stale(sl, compute_shopping(_ws(), MONDAY))

    # more onion needed after the plan grows: the onion check is cleared, lentils stay checked
    savory = _db.session.execute(_db.select(Recipe).filter_by(name="Test savory oats")).scalar_one()
    _plan(savory, 4, "lunch", 1)
    assert is_stale(sl, compute_shopping(_ws(), MONDAY))
    sl = build_list(_ws(), MONDAY)
    _db.session.commit()
    by_food = {i.food_id: i for i in sl.items}
    assert by_food[foods[LENTILS].id].checked is True
    assert by_food[foods[ONION].id].checked is False and by_food[foods[ONION].id].checked_at is None
    assert by_food[foods[ONION].id].buy_grams == pytest.approx(275 + 55)
    assert _db.session.execute(_db.select(_db.func.count(ShoppingList.id))).scalar() == 1   # one list per week
    assert _db.session.execute(_db.select(_db.func.count(ShoppingItem.id))).scalar() == 8   # old rows replaced

    for item in sl.items:                 # shopped: everything checked off
        set_checked(item, True)
    _db.session.commit()
    assert all(i.checked for i in build_list(_ws(), MONDAY).items)


def test_text_only_recipes_still_list_their_lines(app, db):
    r = Recipe(workspace_id=_ws(), name="Text soup (fake)", servings=2, ingredients="1 onion\n2 cups broth")
    _db.session.add(r)
    _db.session.commit()
    _plan(r, 0, "dinner", 4)
    out = compute_shopping(_ws(), MONDAY)
    assert out["items"] == []
    assert [(t["item"], t["quantity"]) for t in out["text_items"]] == [("1 onion", 2), ("2 cups broth", 2)]


def test_workspace_isolation(app, db, make_workspace):
    _setup()
    other = make_workspace("shop-other")
    assert compute_shopping(other.id, MONDAY) == {"items": [], "text_items": [], "planned": 0}
