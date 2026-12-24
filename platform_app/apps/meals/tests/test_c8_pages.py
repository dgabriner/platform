"""C8 pages: foods and pantry, recipe nutrition and ingredients, the week plan with the plan
helper, and the saved shopping list with check-off. Roles and workspace isolation as elsewhere."""
import io

from platform_app.apps.meals.models.food import Food
from platform_app.apps.meals.models.pantry_item import PantryItem
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.models.shopping_list import ShoppingItem
from platform_app.core.extensions import db as _db

from ._c8 import BROTH, LENTILS, OATS, SOUP, add_library, add_recipe, fixture_text, load_foods

WEEK = "2026-10-12"


def _food(fdc_id):
    return _db.session.execute(_db.select(Food).filter_by(fdc_id=fdc_id)).scalar_one()


def _upload(client, data: bytes, name="foods.json"):
    return client.post("/meals/foods/import", data={"file": (io.BytesIO(data), name)},
                       content_type="multipart/form-data", follow_redirects=True)


def test_foods_page_import_section_pantry(client, db, login, member):
    login(member)
    html = _upload(client, fixture_text().encode()).get_data(as_text=True)
    assert "Imported 33 new and updated 0 food(s)" in html and html.count('data-row="food"') == 33
    assert 'data-fdc-live="off"' in html and "MEALS_FDC_LIVE=1" in html
    again = _upload(client, fixture_text().encode()).get_data(as_text=True)
    assert "Imported 0 new and updated 33" in again
    lentils = _food(LENTILS)
    client.post(f"/meals/foods/{lentils.id}/section", data={"store_section": "frozen"})
    assert _food(LENTILS).store_section == "frozen"
    bad = client.post(f"/meals/foods/{lentils.id}/section", data={"store_section": "attic"},
                      follow_redirects=True).get_data(as_text=True)
    assert "store section must be one of" in bad
    html = client.post("/meals/foods/pantry", data={"food_id": _food(OATS).id, "quantity": "2", "unit": "cup"},
                       follow_redirects=True).get_data(as_text=True)
    assert "Added pantry: Cereals, oats" in html and 'data-row="pantry-item"' in html
    pid = _db.session.execute(_db.select(PantryItem.id)).scalar_one()
    assert _db.session.get(PantryItem, pid).grams == 162.0
    bad = client.post("/meals/foods/pantry", data={"food_id": _food(OATS).id, "quantity": "1", "unit": "clove"},
                      follow_redirects=True).get_data(as_text=True)
    assert "enter the amount in grams" in bad
    client.post(f"/meals/foods/pantry/{pid}/delete")
    assert _db.session.get(PantryItem, pid) is None


def test_foods_import_cap_and_bad_file(client, db, login, member):
    from platform_app.apps.meals import fdc
    login(member)
    big = b"[" + b" " * fdc.MAX_UPLOAD_BYTES + b"]"
    assert "MiB" in _upload(client, big).get_data(as_text=True)
    assert "not FoodData Central" in _upload(client, b'{"hello": 1}').get_data(as_text=True)
    assert _db.session.execute(_db.select(Food)).first() is None


def test_live_lookup_page_is_off(client, db, login, member):
    login(member)
    html = client.post("/meals/foods/lookup", data={"fdc_id": "171583"}, follow_redirects=True).get_data(as_text=True)
    assert "Live FDC lookup is off" in html and _db.session.execute(_db.select(Food)).first() is None


def test_food_delete_needs_admin_and_no_recipe_use(client, db, login, member, admin_user):
    add_recipe(*SOUP)
    login(member)
    lentils = _food(LENTILS)
    assert client.post(f"/meals/foods/{lentils.id}/delete").status_code == 403
    client.post("/logout")
    login(admin_user)
    html = client.post(f"/meals/foods/{lentils.id}/delete", follow_redirects=True).get_data(as_text=True)
    assert "used by 1 recipe ingredient" in html and _food(LENTILS)
    oats = _food(OATS)
    client.post(f"/meals/foods/{oats.id}/delete")
    assert _db.session.execute(_db.select(Food).filter_by(fdc_id=OATS)).scalar() is None


def test_viewer_sees_foods_read_only(client, db, login, viewer):
    load_foods()
    login(viewer)
    html = client.get("/meals/foods/").get_data(as_text=True)
    assert html.count('data-row="food"') == 33 and "Import foods" not in html and "data-pantry-form" not in html
    assert client.post("/meals/foods/import", data={}).status_code == 403
    assert client.post("/meals/foods/pantry", data={}).status_code == 403


def test_recipe_detail_nutrition_and_ingredient_form(client, db, login, member):
    soup = add_recipe(*SOUP)
    login(member)
    html = client.get(f"/meals/recipes/{soup.id}").get_data(as_text=True)
    assert 'data-detail-nutrition="complete"' in html and html.count('data-row="ingredient-row"') == 4
    assert "<b>361.9</b> kcal" in html and "1447.8 kcal" in html          # fixtures/fdc/README.md
    assert html.count('data-row="nutrient"') == 7
    r = client.post(f"/meals/recipes/{soup.id}/ingredients",
                    data={"food_id": _food(OATS).id, "quantity": "0.5", "unit": "cup"}, follow_redirects=True)
    assert "Added 40 g Cereals, oats" in r.get_data(as_text=True)
    bad = client.post(f"/meals/recipes/{soup.id}/ingredients", data={"food_id": _food(BROTH).id, "quantity": "1",
                                                                      "unit": "slice"}, follow_redirects=True)
    assert "enter the amount in grams" in bad.get_data(as_text=True)
    ing = soup.ingredient_rows[-1]
    client.post(f"/meals/recipes/{soup.id}/ingredients/{ing.id}/delete")
    assert len(_db.session.get(type(soup), soup.id).ingredient_rows) == 4


def test_recipe_ingredient_refuses_other_workspace_food(client, db, login, member, make_workspace):
    soup = add_recipe(*SOUP)
    other = make_workspace("pages-other")
    theirs = load_foods(other.id)[OATS]
    login(member)
    html = client.post(f"/meals/recipes/{soup.id}/ingredients", data={"food_id": theirs.id, "grams": "50"},
                       follow_redirects=True).get_data(as_text=True)
    assert "not found in this workspace" in html and len(soup.ingredient_rows) == 4
    page = client.get("/meals/foods/").get_data(as_text=True)
    assert f'data-id="{theirs.id}"' not in page and f'value="{theirs.id}"' not in page


def test_plan_page_preview_apply_and_validation(client, db, login, member, viewer):
    add_library()
    login(member)
    page = client.get(f"/meals/plan/?week={WEEK}").get_data(as_text=True)
    assert "data-plan-form" in page and page.count('data-row="plan-day"') == 7
    form = {"week": WEEK, "kcal_min": "1500", "kcal_max": "1800", "people": "1", "max_portions": "2",
            "exclusions": "peanut", "meal_breakfast": "1", "meal_lunch": "1", "meal_dinner": "1"}
    preview = client.post("/meals/plan/suggest", data={**form, "action": "preview"}).get_data(as_text=True)
    assert 'data-plan-preview="ok"' in preview and preview.count('data-row="plan-slot"') == 21
    assert "peanut butter toast (excluded" in preview.lower() and _db.session.execute(_db.select(PlanEntry)).first() is None
    bad = client.post("/meals/plan/suggest", data={**form, "kcal_min": "2000", "kcal_max": "1000"})
    assert bad.status_code == 422 and "calorie range" in bad.get_data(as_text=True)
    applied = client.post("/meals/plan/suggest", data={**form, "action": "apply"}, follow_redirects=True)
    html = applied.get_data(as_text=True)
    assert "Planned 21 meal(s)" in html and html.count('data-in-range="yes"') == 7
    client.post("/logout")
    login(viewer)
    view = client.get(f"/meals/plan/?week={WEEK}").get_data(as_text=True)
    assert "data-plan-form" not in view and view.count('data-in-range="yes"') == 7
    assert client.post("/meals/plan/suggest", data=form).status_code == 403


def test_shopping_build_stale_rebuild_and_check(client, db, login, member, viewer, make_workspace):
    soup = add_recipe(*SOUP)
    _db.session.add(PlanEntry(workspace_id=soup.workspace_id, recipe_id=soup.id,
                              day=__import__("datetime").date(2026, 10, 13), meal="lunch", servings=8))
    _db.session.commit()
    login(member)
    preview = client.get(f"/meals/shopping?week={WEEK}").get_data(as_text=True)
    assert 'data-saved="no"' in preview and preview.count('data-row="shop-item"') == 4
    assert "768 g" in preview                                  # 2 cups lentils x 8/4 servings
    html = client.post("/meals/shopping/build", data={"week": WEEK}, follow_redirects=True).get_data(as_text=True)
    assert 'data-saved="yes"' in html and "0 of 4 checked off" in html
    lentils_item = _db.session.execute(_db.select(ShoppingItem).filter_by(food_id=_food(LENTILS).id)).scalar_one()
    part = client.post(f"/meals/shopping/items/{lentils_item.id}/check", data={"checked": "1"},
                       headers={"HX-Request": "true"}).get_data(as_text=True)
    assert part.lstrip().startswith("{#") is False and 'data-checked="yes"' in part and "<s>Lentils, raw</s>" in part
    # pantry covers some onion: the saved list goes stale; a rebuild keeps the lentil check
    client.post("/meals/foods/pantry", data={"food_id": _food(170000).id, "grams": "100"})
    assert "data-shop-stale" in client.get(f"/meals/shopping?week={WEEK}").get_data(as_text=True)
    html = client.post("/meals/shopping/build", data={"week": WEEK}, follow_redirects=True).get_data(as_text=True)
    assert "data-shop-stale" not in html and "1 of 4 checked off" in html and "100 g at home" in html
    lentils_item = _db.session.execute(_db.select(ShoppingItem).filter_by(food_id=_food(LENTILS).id)).scalar_one()
    client.post(f"/meals/shopping/items/{lentils_item.id}/check", data={"checked": "0"})
    assert _db.session.get(ShoppingItem, lentils_item.id).checked is False
    client.post("/logout")
    login(viewer)
    assert client.post(f"/meals/shopping/items/{lentils_item.id}/check", data={"checked": "1"}).status_code == 403
    assert client.post("/meals/shopping/build", data={"week": WEEK}).status_code == 403
    assert "data-check-toggle" not in client.get(f"/meals/shopping?week={WEEK}").get_data(as_text=True)


def test_shopping_item_of_other_workspace_is_404(client, db, login, member, make_workspace):
    from platform_app.apps.meals.models.shopping_list import ShoppingList
    other = make_workspace("shop-other")
    sl = ShoppingList(workspace_id=other.id, week_start=__import__("datetime").date(2026, 10, 12))
    sl.items.append(ShoppingItem(workspace_id=other.id, name="Theirs", store_section="other",
                                 needed_grams=1, pantry_grams=0, buy_grams=1, position=0))
    _db.session.add(sl)
    _db.session.commit()
    login(member)
    assert client.post(f"/meals/shopping/items/{sl.items[0].id}/check", data={"checked": "1"}).status_code == 404


def test_home_links_and_shopping_in_grams(client, db, login, member):
    soup = add_recipe(*SOUP)
    from platform_app.apps.meals import week_start
    _db.session.add(PlanEntry(workspace_id=soup.workspace_id, recipe_id=soup.id, day=week_start(), meal="dinner"))
    _db.session.commit()
    login(member)
    html = client.get("/meals/").get_data(as_text=True)
    assert "data-meal-links" in html and "/meals/plan/" in html and "/meals/foods/" in html
    assert html.count('data-row="shopping-item"') == 4 and "384 g" in html


def test_seed_adds_foods_and_ingredients_in_grams(client, db, login, viewer):
    from platform_app.apps.meals import seed
    from platform_app.apps.meals.models.recipe import Recipe
    from platform_app.apps.meals.nutrition import recipe_nutrition
    seed()
    db.session.commit()
    recipes = {r.name: r for r in db.session.execute(db.select(Recipe)).scalars()}
    # test-change: flask seed now also writes kitchen demonstration recipes, foods and pantry
    originals = [recipes[n] for n in ("Example Lentil Soup (fake)", "Example Overnight Oats (fake)",
                                      "Example Sourdough Toast (fake)")]
    assert [len(r.ingredient_rows) for r in originals] == [4, 4, 2]
    assert all(recipe_nutrition(r)["complete"] for r in originals)
    assert db.session.execute(db.select(db.func.count(Food.id))).scalar() >= 33
    assert db.session.execute(db.select(db.func.count(PantryItem.id))).scalar() >= 1
    login(viewer)
    html = client.get("/meals/shopping").get_data(as_text=True)
    assert 'data-shopping-print' in html and 'data-row="shop-item"' in html
