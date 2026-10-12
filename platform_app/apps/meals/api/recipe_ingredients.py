"""/api/v1/recipes/<id>/ingredients and /nutrition (C8): a recipe's ingredients in grams (give
grams, or a quantity and a unit converted with the food's FDC portions) and its nutrition from
FDC values. Uses the recipe token scopes (recipes:read, recipes:write)."""
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate
from sqlalchemy.orm import selectinload

from platform_app.apps.meals.edits import EditError, add_ingredient
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.apps.meals.models.recipe_ingredient import RecipeIngredient
from platform_app.apps.meals.nutrition import recipe_nutrition
from platform_app.apps.meals.units import UNITS
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.extensions import db

blp = Blueprint("meal_recipe_ingredients_api", __name__, url_prefix="/api/v1/recipes",
                description="Recipe ingredients in grams and nutrition from FoodData Central "
                            "(read: viewer, write: member, delete: admin; token scopes: recipes:read, recipes:write)")


class MealIngredientSchema(Schema):
    id = fields.Integer(dump_only=True)
    recipe_id = fields.Integer(dump_only=True)
    food_id = fields.Integer(required=True)
    food = fields.Function(lambda i: i.food.description if i.food else None, dump_only=True)
    grams = fields.Float(validate=validate.Range(min=0, min_inclusive=False),
                         metadata={"description": "canonical amount; give this or quantity and unit"})
    quantity = fields.Float(validate=validate.Range(min=0, min_inclusive=False))
    unit = fields.String(validate=validate.Length(max=20), metadata={"description": ", ".join(UNITS)})
    note = fields.String(allow_none=True, validate=validate.Length(max=200))
    position = fields.Integer(dump_only=True)


class MealNutritionSchema(Schema):
    recipe_id = fields.Integer()
    servings = fields.Integer()
    grams = fields.Float()
    complete = fields.Boolean()
    totals = fields.Dict(keys=fields.String(), values=fields.Float(),
                         metadata={"description": "FDC nutrient number -> amount for the whole recipe"})
    per_serving = fields.Dict(keys=fields.String(), values=fields.Float())
    units = fields.Dict(keys=fields.String(), values=fields.String())
    missing = fields.Dict(keys=fields.String(), values=fields.List(fields.String()))


def _recipe(recipe_id) -> Recipe:
    return Recipe.get_scoped_or_404(recipe_id, f"Recipe {recipe_id} not found")


def nutrition_payload(recipe) -> dict:
    from platform_app.apps.meals.fdc import TRACKED
    n = recipe_nutrition(recipe)
    return {"recipe_id": recipe.id, "servings": n["servings"], "grams": round(n["grams"], 3),
            "complete": n["complete"], "totals": {k: round(v, 4) for k, v in n["totals"].items()},
            "per_serving": {k: round(v, 4) for k, v in n["per_serving"].items()},
            "units": {k: u for k, (_label, u) in TRACKED.items()}, "missing": n["missing"]}


@blp.get("/<int:recipe_id>/ingredients")
@blp.doc(security=BEARER)
@blp.response(200, MealIngredientSchema(many=True))
@requires_role("viewer")
@requires_scope("recipes:read")
def list_ingredients(recipe_id):
    """The recipe's ingredients in grams, in order."""
    recipe = _recipe(recipe_id)
    return db.session.execute(db.select(RecipeIngredient).where(
        RecipeIngredient.recipe_id == recipe.id, RecipeIngredient.workspace_id == recipe.workspace_id,
    ).options(selectinload(RecipeIngredient.food)).order_by(
        RecipeIngredient.position, RecipeIngredient.id)).scalars().all()


@blp.post("/<int:recipe_id>/ingredients")
@blp.doc(security=BEARER)
@blp.arguments(MealIngredientSchema)
@blp.response(201, MealIngredientSchema)
@requires_role("member")
@requires_scope("recipes:write")
def create_ingredient(data, recipe_id):
    """Add an ingredient: a food of this workspace with grams, or a quantity and a unit (422 when
    the unit cannot be converted for that food)."""
    recipe = _recipe(recipe_id)
    try:
        ing = add_ingredient(recipe, data["food_id"], grams=data.get("grams"), quantity=data.get("quantity"),
                             unit=data.get("unit"), note=data.get("note"))
    except EditError as exc:
        abort(422, message=str(exc))
    db.session.commit()
    return ing


@blp.delete("/<int:recipe_id>/ingredients/<int:item_id>")
@blp.doc(security=BEARER)
@blp.response(204)
@requires_role("admin")
@requires_scope("recipes:write")
def delete_ingredient(recipe_id, item_id):
    """Remove an ingredient from the recipe (admin and above, like other API deletes)."""
    recipe = _recipe(recipe_id)
    ing = db.session.execute(RecipeIngredient.scoped().where(RecipeIngredient.id == item_id,
                                                             RecipeIngredient.recipe_id == recipe.id)).scalar()
    if ing is None:
        abort(404, message=f"Ingredient {item_id} not found")
    db.session.delete(ing)
    db.session.commit()


@blp.get("/<int:recipe_id>/nutrition")
@blp.doc(security=BEARER)
@blp.response(200, MealNutritionSchema)
@requires_role("viewer")
@requires_scope("recipes:read")
def get_nutrition(recipe_id):
    """Totals and per serving for the tracked FDC nutrients (208 kcal, 203 protein g, 204 fat g,
    205 carbohydrate g, 291 fiber g, 269 sugars g, 307 sodium mg)."""
    return nutrition_payload(_recipe(recipe_id))
