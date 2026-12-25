"""Ingredient substitutions (meal_substitutions), optionally tied to one recipe."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.meals.models.food import Food
from platform_app.apps.meals.models.recipe import Recipe


class Substitution(WorkspaceScoped, db.Model):
    __tablename__ = "meal_substitutions"

    id = db.Column(db.Integer, primary_key=True)
    recipe_id = db.Column(db.Integer, db.ForeignKey("meal_recipes.id", ondelete="CASCADE"),
                          nullable=True, index=True)
    recipe = db.relationship(Recipe, backref=db.backref(
        "substitutions", cascade="all, delete-orphan", passive_deletes=True))
    food_id = db.Column(db.Integer, db.ForeignKey("meal_foods.id"), nullable=False, index=True)
    food = db.relationship(Food, foreign_keys=[food_id])
    substitute_food_id = db.Column(db.Integer, db.ForeignKey("meal_foods.id"), nullable=False, index=True)
    substitute = db.relationship(Food, foreign_keys=[substitute_food_id])
    ratio = db.Column(db.Float, nullable=False, default=1.0)
    note = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __str__(self):
        return f"{self.food} -> {self.substitute}"

    def __repr__(self):
        return f"<Substitution {self.id}>"
