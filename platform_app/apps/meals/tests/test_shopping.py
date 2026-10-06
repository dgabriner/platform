"""Meals shopping list aggregation (fake recipes, no network)."""
from datetime import date

from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.apps.meals.shopping import parse_ingredients, shopping_list
from platform_app.core.extensions import db
from platform_app.core.testing import make_row


def test_parse_ingredients_skips_blank_lines():
    assert parse_ingredients("a\n\n  b  \n") == ["a", "b"]
    assert parse_ingredients(None) == []


def test_shopping_list_aggregates_and_scales(app, db):
    soup = make_row(Recipe, name="Soup (fake)", servings=4,
                    ingredients="2 cups lentils\n1 onion")
    oats = make_row(Recipe, name="Oats (fake)", servings=2,
                    ingredients="1 cup oats\n1 onion")
    entries = [
        make_row(PlanEntry, recipe_id=soup.id, day=date(2026, 10, 5), meal="dinner", servings=8),
        make_row(PlanEntry, recipe_id=oats.id, day=date(2026, 10, 6), meal="breakfast", servings=2),
    ]
    # reload with relationships
    entries = db.session.execute(db.select(PlanEntry).where(PlanEntry.id.in_([e.id for e in entries]))).scalars().all()
    items = {r["item"]: r for r in shopping_list(entries)}
    assert items["2 cups lentils"]["quantity"] == 2  # 8/4 scale
    assert items["1 onion"]["quantity"] == 3  # 2 from soup + 1 from oats


def test_home_and_print_show_shopping_list(client, login, viewer, app, db):
    from platform_app.apps.meals import seed
    seed()
    db.session.commit()
    login(viewer)
    html = client.get("/meals/").data.decode()
    assert 'data-shopping-list' in html and "Shopping list" in html
    assert 'data-row="shopping-item"' in html
    printable = client.get("/meals/shopping").data.decode()
    assert 'data-shopping-print' in printable and "Shopping list" in printable
