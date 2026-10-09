"""C8 acceptance (a): nutrition totals match FoodData Central for the test recipes, from the
checked-in FDC fixture JSON. No network. Also the loader's formats, caps and idempotency."""
import json

import pytest

from platform_app.apps.meals import fdc
from platform_app.apps.meals.models.food import Food, Nutrient
from platform_app.apps.meals.nutrition import kcal_per_serving, recipe_nutrition
from platform_app.core.extensions import db as _db

from ._c8 import (BANANA, BREAD, BROTH, BUTTER, CHIA, CUMIN, LENTILS, MILK, OATS, ONION, OATS_RECIPE, SOUP, TOAST,
                  add_recipe, fdc_per_100g, fixture_text, load_foods)


def _expected(rows_grams):
    """Totals computed from the raw fixture JSON, independent of the app's tables."""
    per = fdc_per_100g()
    out = {}
    for fdc_id, grams in rows_grams:
        for num, amount in per[fdc_id].items():
            out[num] = out.get(num, 0.0) + grams / 100.0 * amount
    return out


def test_recipe_totals_match_fdc_for_the_three_test_recipes(app, db):
    foods = load_foods()
    soup = add_recipe(*SOUP, foods=foods)
    oats = add_recipe(*OATS_RECIPE, foods=foods)
    toast = add_recipe(*TOAST, foods=foods)

    # grams come from FDC portions at the edge: 2 cups lentils = 2 x 192 g, and so on
    assert [round(i.grams, 6) for i in soup.ingredient_rows] == [384.0, 110.0, 884.0, 2.1]
    assert [round(i.grams, 6) for i in oats.ingredient_rows] == [81.0, 244.0, 28.349523, 118.0]
    assert [round(i.grams, 6) for i in toast.ingredient_rows] == [60.0, 14.2]

    cases = [
        (soup, [(LENTILS, 384.0), (ONION, 110.0), (BROTH, 884.0), (CUMIN, 2.1)], 1447.755, 361.93875),
        (oats, [(OATS, 81.0), (MILK, 244.0), (CHIA, 28.349523125), (BANANA, 118.0)], 698.6287, 349.3143),
        (toast, [(BREAD, 60.0), (BUTTER, 14.2)], 265.014, 265.014),
    ]
    for recipe, rows, kcal_total, kcal_serving in cases:
        n = recipe_nutrition(recipe)
        exp = _expected(rows)
        for num in fdc.TRACKED:                      # every tracked nutrient, straight from the JSON
            assert n["totals"][num] == pytest.approx(exp.get(num, 0.0), abs=1e-9), (recipe.name, num)
        assert n["totals"]["208"] == pytest.approx(kcal_total, abs=1e-4)      # hand-checked (README)
        assert kcal_per_serving(recipe) == pytest.approx(kcal_serving, abs=1e-4)
        assert n["complete"] is True
    assert recipe_nutrition(soup)["totals"]["203"] == pytest.approx(98.28481, abs=1e-6)


def test_missing_fdc_nutrient_is_reported_not_counted_as_zero(app, db):
    oats = add_recipe(*OATS_RECIPE)
    n = recipe_nutrition(oats)
    assert n["missing"] == {"269": ["Seeds, chia seeds, dried"]}       # FDC lists no sugars for chia
    assert n["totals"]["269"] == pytest.approx(27.5553, abs=1e-4)
    assert n["complete"] is True                                     # energy is known for all four


def test_single_food_equals_fdc_value_exactly(app, db):
    foods = load_foods()
    r = add_recipe("100 g oats", 1, [(OATS, 100, "g")], foods=foods)
    assert recipe_nutrition(r)["totals"]["208"] == 379.0
    assert foods[OATS].per_100g() == fdc_per_100g()[OATS]


def test_loader_reads_full_list_single_food_bulk_file_and_search_results(app, db):
    from platform_app.core.workspaces import ensure_default_workspace
    ws = ensure_default_workspace().id
    first = fdc.load_fdc_json(fixture_text(), ws)
    assert first["created"] == 33 and first["errors"] == [] and first["no_energy"] == []
    lentils = _db.session.execute(_db.select(Food).filter_by(fdc_id=LENTILS)).scalar_one()
    assert lentils.store_section == "pantry" and lentils.category == "Legumes and Legume Products"
    assert lentils.portions == [{"label": "tablespoon", "amount": 1.0, "grams": 12.0},
                                {"label": "cup", "amount": 1.0, "grams": 192.0}]
    # idempotent re-import: same rows, updated in place
    again = fdc.load_fdc_json(fixture_text(), ws)
    assert (again["created"], again["updated"]) == (0, 33)
    assert _db.session.execute(_db.select(_db.func.count(Food.id))).scalar() == 33
    # one untrimmed GET /v1/food answer
    one = fdc.load_fdc_json(fixture_text("food_171583_full.json"), ws)
    assert one["updated"] == 1
    # bulk download wrapper
    bulk = json.dumps({"SRLegacyFoods": json.loads(fixture_text())[:2]})
    assert fdc.load_fdc_json(bulk, ws)["updated"] == 2
    # abridged search result: FDC rounds its values (lentil protein 24.6 for 24.63), so the stored
    # full values and portions stay
    s = fdc.load_fdc_json(fixture_text("search_lentils_abridged.json"), ws)
    assert s["updated"] == 1
    _db.session.expire_all()
    lentils = _db.session.get(Food, lentils.id)
    assert lentils.per_100g() == fdc_per_100g()[LENTILS] and len(lentils.portions) == 2
    assert {n.unit for n in lentils.nutrients} == {"kcal", "g", "mg"}


def test_search_result_alone_creates_a_food_with_its_rounded_values(app, db):
    from platform_app.core.workspaces import ensure_default_workspace
    fdc.load_fdc_json(fixture_text("search_lentils_abridged.json"), ensure_default_workspace().id)
    f = _db.session.execute(_db.select(Food).filter_by(fdc_id=LENTILS)).scalar_one()
    assert f.per_100g()["208"] == 352.0 and f.per_100g()["203"] == 24.6 and f.portions == []


def test_loader_line_errors_duplicates_and_bad_json(app, db):
    from platform_app.core.workspaces import ensure_default_workspace
    ws = ensure_default_workspace().id
    recs = json.loads(fixture_text())[:2]
    text = json.dumps([recs[0], {"description": "no id"}, {"fdcId": 5}, recs[0], recs[1]])
    r = fdc.load_fdc_json(text, ws)
    assert r["created"] == 2
    assert r["errors"] == ["food 2: food record without a numeric fdcId", "food 3: food 5 has no description",
                           f"food 4: fdcId {recs[0]['fdcId']} is repeated in this file"]
    with pytest.raises(fdc.FdcFormatError):
        fdc.load_fdc_json("{not json", ws)
    with pytest.raises(fdc.FdcFormatError):
        fdc.load_fdc_json('{"hello": 1}', ws)


def test_loader_caps(app, db, monkeypatch):
    from platform_app.core.workspaces import ensure_default_workspace
    ws = ensure_default_workspace().id
    with pytest.raises(fdc.ImportLimitError, match="too large"):
        fdc.decode_upload(b" " * (fdc.MAX_UPLOAD_BYTES + 1))
    with pytest.raises(fdc.ImportLimitError, match="too large"):
        fdc.load_fdc_json(" " * (fdc.MAX_UPLOAD_BYTES + 1), ws)
    too_many = json.dumps([{"fdcId": i, "description": f"f{i}"} for i in range(1, fdc.MAX_FOODS + 2)])
    with pytest.raises(fdc.ImportLimitError, match="too many foods"):
        fdc.load_fdc_json(too_many, ws)
    assert _db.session.execute(_db.select(_db.func.count(Food.id))).scalar() == 0


def test_energy_falls_back_to_atwater_for_foundation_foods(app, db):
    from platform_app.core.workspaces import ensure_default_workspace
    rec = {"fdcId": 999001, "description": "Foundation style food (fake)", "dataType": "Foundation",
           "foodNutrients": [
               {"nutrient": {"id": 2048, "number": "958", "name": "Energy (Atwater Specific Factors)",
                             "unitName": "kcal"}, "amount": 120.5},
               {"nutrient": {"id": 1003, "number": "203", "name": "Protein", "unitName": "g"}, "amount": 3.0}]}
    fdc.load_fdc_json(json.dumps(rec), ensure_default_workspace().id)
    f = _db.session.execute(_db.select(Food).filter_by(fdc_id=999001)).scalar_one()
    assert f.per_100g() == {"208": 120.5, "203": 3.0}
    assert _db.session.execute(_db.select(Nutrient.name).filter_by(food_id=f.id, number="208")).scalar() == \
        "Energy (Energy (Atwater Specific Factors))"


def test_reimport_keeps_an_edited_store_section(app, db):
    foods = load_foods()
    foods[ONION].store_section = "pantry"
    _db.session.commit()
    load_foods()
    _db.session.expire_all()
    assert _db.session.get(Food, foods[ONION].id).store_section == "pantry"
