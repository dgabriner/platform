"""Search source for the recipe library (meal_recipes) (P3.5). See docs/search.md."""
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.core.search import SearchSource

SOURCES = [SearchSource(app="meals", label="Recipes", model=Recipe,
                        columns=("name", "tags", "ingredients"),
                        title="name", subtitle="tags", endpoint="meals.home",
                        scope="recipes:read")]
