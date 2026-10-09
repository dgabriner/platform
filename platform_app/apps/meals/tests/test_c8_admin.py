"""C8 admin: every new Meal Planner view is owner-only, lists, and bulk deletes real rows row by
row (core hook, no fast_mass_delete); a food used by a recipe is never deleted."""
import re
from datetime import date

from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db as _db

from ._c8 import ONION, SOUP, add_recipe, load_foods

ENDPOINTS = ("admin_meal_foods", "admin_meal_nutrients", "admin_meal_recipe_ingredients", "admin_meal_pantry_items",
             "admin_meal_plans", "admin_meal_shopping_lists", "admin_meal_shopping_items")


def _csrf(client, endpoint):
    page = client.get(f"/admin/{endpoint}/").get_data(as_text=True)
    return re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', page).group(1)


def _bulk(client, endpoint, ids):
    return client.post(f"/admin/{endpoint}/action/", follow_redirects=True,
                       data={"action": "delete", "rowid": [str(i) for i in ids], "csrf_token": _csrf(client, endpoint)})


def _views(app):
    admin = app.extensions["admin"][0]
    return {v.endpoint: v for v in admin._views if v.endpoint in ENDPOINTS}


def test_views_are_registered_owner_only_and_list(app, client, db, login, owner, member):
    views = _views(app)
    assert set(views) == set(ENDPOINTS)
    assert all(isinstance(v, OwnerModelView) and not v.fast_mass_delete for v in views.values())
    load_foods()
    login(member)
    assert client.get("/admin/admin_meal_foods/").status_code == 403
    client.post("/logout")
    login(owner)
    for ep in ENDPOINTS:
        assert client.get(f"/admin/{ep}/").status_code == 200, ep
    food_id = _db.session.execute(_db.text("SELECT id FROM meal_foods ORDER BY id LIMIT 1")).scalar()
    assert client.get(f"/admin/admin_meal_foods/edit/?id={food_id}").status_code == 200


def _rows():
    """Two deletable rows per view (fresh foods that no recipe uses, for the food view)."""
    from platform_app.apps.meals.models.food import Food, Nutrient
    from platform_app.apps.meals.models.meal_plan import MealPlan
    from platform_app.apps.meals.models.pantry_item import PantryItem
    from platform_app.apps.meals.models.recipe import Recipe
    from platform_app.apps.meals.models.recipe_ingredient import RecipeIngredient
    from platform_app.apps.meals.models.shopping_list import ShoppingItem, ShoppingList

    def food(n):
        return Food(fdc_id=900000 + n, description=f"Bulk food {n} (fake)", store_section="other")

    sl = ShoppingList(week_start=date(2026, 1, 5))
    r = Recipe(name="Bulk recipe (fake)")
    return {
        "admin_meal_foods": [food(1), food(2)],
        "admin_meal_nutrients": [Nutrient(food=food(3), number="208", name="Energy", unit="kcal", amount=1.0),
                                 Nutrient(food=food(4), number="208", name="Energy", unit="kcal", amount=2.0)],
        "admin_meal_recipe_ingredients": [RecipeIngredient(recipe=r, food=food(5), grams=10.0),
                                          RecipeIngredient(recipe=r, food=food(6), grams=20.0)],
        "admin_meal_pantry_items": [PantryItem(food=food(7), grams=5.0), PantryItem(food=food(8), grams=6.0)],
        "admin_meal_plans": [MealPlan(week_start=date(2026, 1, 5), kcal_min=1, kcal_max=2),
                             MealPlan(week_start=date(2026, 1, 12), kcal_min=1, kcal_max=2)],
        "admin_meal_shopping_lists": [ShoppingList(week_start=date(2026, 2, 2)),
                                      ShoppingList(week_start=date(2026, 2, 9))],
        "admin_meal_shopping_items": [ShoppingItem(shopping_list=sl, name="a"),
                                      ShoppingItem(shopping_list=sl, name="b")],
    }


def test_bulk_delete_real_rows_on_every_new_view(app, client, db, login, owner):
    views = _views(app)
    login(owner)
    problems = []
    for ep, rows in _rows().items():
        _db.session.add_all(rows)
        _db.session.commit()
        ids = [r.id for r in rows]
        body = _bulk(client, ep, ids).get_data(as_text=True)
        _db.session.expire_all()
        left = [i for i in ids if _db.session.get(views[ep].model, i) is not None]
        if "2 records were successfully deleted" not in body or left:
            problems.append((ep, left))
    assert problems == []


def test_food_used_by_a_recipe_is_not_deleted(app, client, db, login, owner):
    from platform_app.apps.meals.models.food import Food
    foods = load_foods()
    add_recipe(*SOUP, foods=foods)
    login(owner)
    onion = foods[ONION].id
    body = _bulk(client, "admin_meal_foods", [onion]).get_data(as_text=True)
    assert "is used by 1 recipe ingredient(s)" in body
    _db.session.expire_all()
    assert _db.session.get(Food, onion) is not None
