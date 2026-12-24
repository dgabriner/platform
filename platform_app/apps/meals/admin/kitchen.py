"""Admin views for kitchen tables added after C8."""
from platform_app.apps.meals.models.experiment import Experiment, ExperimentRun
from platform_app.apps.meals.models.food_price import FoodPrice
from platform_app.apps.meals.models.ingredient_group import IngredientGroup
from platform_app.apps.meals.models.kitchen_event import EventDish, KitchenEvent
from platform_app.apps.meals.models.leftover import Leftover
from platform_app.apps.meals.models.nutrition_target import DayKind, NutritionTarget
from platform_app.apps.meals.models.recipe_note import RecipeNote
from platform_app.apps.meals.models.recipe_step import RecipeStep
from platform_app.apps.meals.models.recipe_version import RecipeVersion
from platform_app.apps.meals.models.staple import StapleItem, StapleList
from platform_app.apps.meals.models.substitution import Substitution
from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db


class _KitchenAdmin(OwnerModelView):
    column_default_sort = ("id", True)
    page_size = 20


def register(admin):
    views = (
        (IngredientGroup, "Ingredient groups", "admin_meal_ingredient_groups"),
        (RecipeStep, "Recipe steps", "admin_meal_recipe_steps"),
        (RecipeVersion, "Recipe versions", "admin_meal_recipe_versions"),
        (RecipeNote, "Recipe notes", "admin_meal_recipe_notes"),
        (Substitution, "Substitutions", "admin_meal_substitutions"),
        (NutritionTarget, "Nutrition targets", "admin_meal_nutrition_targets"),
        (DayKind, "Day kinds", "admin_meal_day_kinds"),
        (Leftover, "Leftovers", "admin_meal_leftovers"),
        (FoodPrice, "Food prices", "admin_meal_food_prices"),
        (StapleList, "Staple lists", "admin_meal_staple_lists"),
        (StapleItem, "Staple items", "admin_meal_staple_items"),
        (Experiment, "Experiments", "admin_meal_experiments"),
        (ExperimentRun, "Experiment runs", "admin_meal_experiment_runs"),
        (KitchenEvent, "Kitchen events", "admin_meal_kitchen_events"),
        (EventDish, "Event dishes", "admin_meal_event_dishes"),
    )
    for model, name, endpoint in views:
        admin.add_view(_KitchenAdmin(model, db.session, name=name, endpoint=endpoint, category="Meal Planner"))
