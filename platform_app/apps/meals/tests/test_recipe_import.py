"""Meals recipe CSV import. No live services."""
from io import BytesIO

import pytest

from platform_app.apps.meals.import_recipes import MAX_UPLOAD_BYTES, recipes_importer
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.core.testing import BAD_NUMBERS

CSV = (
    "title,servings,minutes,tags,ingredients\n"
    'Lentil soup,$12,"1,234",soup,"onion, garlic"\n'
)


def test_import_creates_and_reimport_updates(app, db):
    with app.test_request_context("/"):
        first = recipes_importer.run(CSV)
        assert first["added"] == 1 and first["updated"] == 0 and first["skipped"] == 0
        again = recipes_importer.run(
            "title,servings,minutes,tags,ingredients\nLentil soup,4,20,stew,lentils\n")
        assert again["added"] == 0 and again["updated"] == 1
    recipe = db.session.execute(db.select(Recipe)).scalar_one()
    assert recipe.name == "Lentil soup" and recipe.servings == 4
    assert recipe.prep_minutes == 20 and recipe.tags == "stew" and recipe.ingredients == "lentils"
    assert db.session.execute(db.select(db.func.count()).select_from(Recipe)).scalar() == 1


def test_lenient_first_import_stores_whole_numbers(app, db):
    with app.test_request_context("/"):
        recipes_importer.run(CSV)
    recipe = db.session.execute(db.select(Recipe)).scalar_one()
    assert recipe.servings == 12 and recipe.prep_minutes == 1234
    assert recipe.ingredients == "onion, garlic"


def test_fractional_servings_are_a_line_error(app, db):
    with app.test_request_context("/"):
        result = recipes_importer.run('title,servings\nSoup,"1,234.50"\n')
    assert result["added"] == 0 and result["skipped"] == 1
    assert any("whole number" in err for err in result["errors"])
    assert db.session.execute(db.select(db.func.count()).select_from(Recipe)).scalar() == 0


@pytest.mark.parametrize("bad", [item for item in BAD_NUMBERS if str(item).strip()] + ["-1"])
def test_servings_bad_numbers(bad):
    rows, errors, skipped = recipes_importer.parse(f"title,servings\nSoup,{bad}\n")
    assert rows == [] and skipped and errors[0].startswith("line ")


def test_import_does_not_touch_another_workspace(app, db, client, login, member, make_workspace):
    other = make_workspace("other-meals")
    other_recipe = Recipe(workspace_id=other.id, name="Lentil soup", servings=1, ingredients="secret")
    db.session.add(other_recipe)
    db.session.commit()
    login(member)
    response = client.post(
        "/meals/recipes/import",
        data={"file": (BytesIO(CSV.encode()), "recipes.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert response.status_code == 200 and "Import complete" in response.get_data(as_text=True)
    db.session.refresh(other_recipe)
    assert other_recipe.servings == 1 and other_recipe.ingredients == "secret"
    assert client.get(f"/meals/recipes/{other_recipe.id}").status_code == 404
    ours = db.session.execute(
        db.select(Recipe).where(Recipe.workspace_id != other.id, Recipe.name == "Lentil soup")).scalar_one()
    assert ours.servings == 12


def test_preview_template_and_roles(client, login, member, viewer, db):
    login(viewer)
    denied = client.post(
        "/meals/recipes/import",
        data={"file": (BytesIO(CSV.encode()), "recipes.csv")},
        content_type="multipart/form-data",
    )
    assert denied.status_code == 403
    template = client.get("/meals/recipes/import/template")
    assert template.status_code == 200
    assert template.data.decode() == "title,servings,minutes,tags,ingredients\n"
    client.post("/logout")
    login(member)
    home = client.get("/meals/")
    assert 'data-import-form="recipes"' in home.get_data(as_text=True)
    assert 'name="csrf_token"' in home.get_data(as_text=True)
    preview = client.post(
        "/meals/recipes/import",
        data={"dry_run": "1", "file": (BytesIO(b"title,servings\nSoup,nan\n"), "recipes.csv")},
        content_type="multipart/form-data",
    )
    page = preview.get_data(as_text=True)
    assert preview.status_code == 200 and 'data-import-preview="meals"' in page
    assert "data-created" not in page and "data-skipped" in page and "finite" in page
    assert db.session.execute(db.select(db.func.count()).select_from(Recipe)).scalar() == 0


def test_bad_encoding_and_huge_cell_are_not_500(client, login, member):
    login(member)
    bad = client.post(
        "/meals/recipes/import",
        data={"file": (BytesIO(b"title\n\xff\n"), "bad.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert bad.status_code == 200 and "UTF-8" in bad.get_data(as_text=True)
    huge = client.post(
        "/meals/recipes/import",
        data={"file": (BytesIO(b"x" * (MAX_UPLOAD_BYTES + 1)), "big.csv")},
        content_type="multipart/form-data",
    )
    assert huge.status_code == 400
    cell = "title,ingredients\nSoup," + ("x" * (200 * 1024)) + "\n"
    rows, errors, _skipped = recipes_importer.parse(cell)
    assert rows == [] and errors and errors[0].startswith("CSV could not be read")
