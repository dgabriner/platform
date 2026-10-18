"""Search source for the recipe library (meal_recipes) (P3.5). See docs/search.md."""
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.core.search import SearchSource

SOURCES = [SearchSource(app="meals", label="Meals", model=Recipe,
                        columns=("name", "tags", "ingredients"),
                        title="name", subtitle="tags", endpoint="meals.recipe_detail_page",
                        endpoint_id_arg="item_id", scope="recipes:read")]
