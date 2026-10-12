"""C8 admin views: foods and nutrients from FDC, recipe ingredients, pantry, week targets and
shopping lists. Owner-only like all of /admin (core OwnerModelView); bulk delete goes row by row
through delete_model, so the food guard below runs for every selected row."""
from wtforms import validators

from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id
from platform_app.apps.meals.models.food import STORE_SECTIONS, Food, Nutrient
from platform_app.apps.meals.models.meal_plan import MealPlan
from platform_app.apps.meals.models.pantry_item import PantryItem
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.apps.meals.models.recipe_ingredient import RecipeIngredient
from platform_app.apps.meals.models.shopping_list import ShoppingItem, ShoppingList

SECTION_CHOICES = [(s, s) for s in STORE_SECTIONS]


def food_in_use(food_id) -> int:
    """Recipe ingredients that use this food (a used food cannot be deleted)."""
    return db.session.execute(db.select(db.func.count(RecipeIngredient.id))
                              .where(RecipeIngredient.food_id == food_id)).scalar()


def _rows_in_workspace(model, workspace_id):
    return db.session.scalars(
        db.select(model).where(model.workspace_id == workspace_id).order_by(model.id)).all()


def _limit_related(field, model, workspace_id):
    """Edit form options stay inside the row's workspace. Create still lists every workspace
    so a posted id is a real choice, then on_model_change refuses a mismatch."""
    field.query = _rows_in_workspace(model, workspace_id)
    field._object_list = None


def _workspace_id(model):
    if model.workspace_id is not None:
        return model.workspace_id
    workspace = getattr(model, "workspace", None)
    return getattr(workspace, "id", None)


def _target_workspace_id(model):
    """The workspace the row will be saved in. On create the id is still empty until flush,
    and the column default uses the request's current workspace. no_autoflush: resolving the
    workspace queries memberships, and a flush here would run the cross-workspace guard first."""
    ws = _workspace_id(model)
    if ws is not None:
        return ws
    with db.session.no_autoflush:
        return current_workspace_id()


def _refuse_other_workspace(row, model, label):
    ws = _target_workspace_id(model)
    if row is None or ws is None:
        return
    if row.workspace_id != ws:
        raise validators.ValidationError(f"{label} must belong to the same workspace")


class FoodAdmin(OwnerModelView):
    column_list = ("id", "fdc_id", "description", "data_type", "category", "store_section", "source",
                   "publication_date", "fetched_at", "workspace")
    column_searchable_list = ("description", "category")
    column_filters = ("fdc_id", "data_type", "category", "store_section", "source", "workspace_id")
    column_default_sort = ("id", True)
    form_columns = ("description", "store_section")       # nutrients and portions come from FDC
    form_choices = {"store_section": SECTION_CHOICES}
    can_create = False

    def on_model_delete(self, model):
        used = food_in_use(model.id)
        if used:
            raise validators.ValidationError(f"{model.description} is used by {used} recipe ingredient(s)")


class NutrientAdmin(OwnerModelView):
    can_create = False
    can_edit = False
    column_list = ("id", "food", "number", "name", "amount", "unit", "fdc_nutrient_id", "workspace_id")
    column_filters = ("number", "food_id", "workspace_id")
    column_default_sort = ("id", True)


class RecipeIngredientAdmin(OwnerModelView):
    column_list = ("id", "recipe", "food", "grams", "quantity", "unit", "note", "position", "workspace")
    column_filters = ("recipe_id", "food_id", "workspace_id")
    column_default_sort = ("id", True)
    form_columns = ("recipe", "food", "grams", "quantity", "unit", "note", "position")
    form_args = {"grams": {"validators": [validators.DataRequired(), validators.NumberRange(min=0.001)]}}

    def edit_form(self, obj=None):
        form = super().edit_form(obj)
        if obj is not None:
            _limit_related(form.food, Food, obj.workspace_id)
            _limit_related(form.recipe, Recipe, obj.workspace_id)
        return form

    def on_model_change(self, form, model, is_created):
        _refuse_other_workspace(model.food, model, "Food")
        _refuse_other_workspace(model.recipe, model, "Recipe")


class PantryItemAdmin(OwnerModelView):
    column_list = ("id", "food", "grams", "note", "workspace", "updated_at")
    column_filters = ("food_id", "workspace_id")
    column_default_sort = ("id", True)
    form_columns = ("food", "grams", "note")
    form_args = {"grams": {"validators": [validators.InputRequired(), validators.NumberRange(min=0)]}}

    def edit_form(self, obj=None):
        form = super().edit_form(obj)
        if obj is not None:
            _limit_related(form.food, Food, obj.workspace_id)
        return form

    def on_model_change(self, form, model, is_created):
        _refuse_other_workspace(model.food, model, "Food")


class MealPlanAdmin(OwnerModelView):
    column_list = ("id", "week_start", "kcal_min", "kcal_max", "people", "exclusions", "meals", "workspace")
    column_filters = ("week_start", "workspace_id")
    column_default_sort = ("id", True)
    form_columns = ("week_start", "kcal_min", "kcal_max", "people", "exclusions", "meals", "notes")


class ShoppingListAdmin(OwnerModelView):
    can_create = False
    column_list = ("id", "week_start", "built_at", "workspace")
    column_filters = ("week_start", "workspace_id")
    column_default_sort = ("id", True)
    form_columns = ("week_start",)


class ShoppingItemAdmin(OwnerModelView):
    can_create = False
    column_list = ("id", "shopping_list", "name", "store_section", "needed_grams", "pantry_grams", "buy_grams",
                   "checked", "checked_at", "workspace_id")
    column_filters = ("list_id", "checked", "store_section", "workspace_id")
    column_default_sort = ("id", True)
    form_columns = ("checked",)


def register(admin):
    cat = "Meal Planner"
    for view, model, name, endpoint in (
            (FoodAdmin, Food, "Foods (FDC)", "admin_meal_foods"),
            (NutrientAdmin, Nutrient, "Nutrients", "admin_meal_nutrients"),
            (RecipeIngredientAdmin, RecipeIngredient, "Recipe ingredients", "admin_meal_recipe_ingredients"),
            (PantryItemAdmin, PantryItem, "Pantry", "admin_meal_pantry_items"),
            (MealPlanAdmin, MealPlan, "Week targets", "admin_meal_plans"),
            (ShoppingListAdmin, ShoppingList, "Shopping lists", "admin_meal_shopping_lists"),
            (ShoppingItemAdmin, ShoppingItem, "Shopping items", "admin_meal_shopping_items")):
        admin.add_view(view(model, db.session, name=name, endpoint=endpoint, category=cat))
