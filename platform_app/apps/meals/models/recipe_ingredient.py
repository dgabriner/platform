"""C8 recipe ingredients in grams (meal_recipe_ingredients). Grams are the canonical amount;
quantity and unit keep what was typed (for example 1 cup) so the page can show it again."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.meals.models.food import Food
from platform_app.apps.meals.models.recipe import Recipe


class RecipeIngredient(WorkspaceScoped, db.Model):
    __tablename__ = "meal_recipe_ingredients"

    id = db.Column(db.Integer, primary_key=True)
    recipe_id = db.Column(db.Integer, db.ForeignKey("meal_recipes.id", ondelete="CASCADE"), nullable=False, index=True)
    recipe = db.relationship(Recipe, backref=db.backref(
        "ingredient_rows", cascade="all, delete-orphan", passive_deletes=True,
        order_by="(RecipeIngredient.position, RecipeIngredient.id)"))
    # No ON DELETE: a food used by a recipe cannot be deleted (pages, API and admin refuse first).
    food_id = db.Column(db.Integer, db.ForeignKey("meal_foods.id"), nullable=False, index=True)
    food = db.relationship(Food)
    grams = db.Column(db.Float, nullable=False)
    quantity = db.Column(db.Float, nullable=True)
    unit = db.Column(db.String(20), nullable=True)
    note = db.Column(db.String(200), nullable=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    group_id = db.Column(db.Integer, db.ForeignKey("meal_ingredient_groups.id", ondelete="SET NULL"),
                         nullable=True, index=True)
    baker_role = db.Column(db.String(20), nullable=True)  # flour, water, salt, preferment, other
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __str__(self):
        return f"{self.grams:g} g {self.food}"

    def __repr__(self):
        return f"<RecipeIngredient {self.id}>"
