"""CSV export of the recipe library (meal_recipes).
One fixed column list (P3.3), shared by the page and the API.
No workspace ids or other internal columns. See docs/export.md."""
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.core.export import export_csv

TABLE = "recipes"
COLUMNS = (
    "id", "name", "servings", "prep_minutes", "tags", "ingredients", "instructions",
    "created_at", "updated_at",
)


def csv_response():
    """Every recipe row of the current workspace as meals-recipes-<date>.csv."""
    return export_csv(Recipe, COLUMNS, app="meals", table=TABLE)
