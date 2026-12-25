"""Structured cooking steps (meal_recipe_steps) for kitchen mode and event scheduling."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.meals.models.recipe import Recipe

STEP_KINDS = ("prep", "mix", "ferment", "cook", "rest", "cool", "chill", "reheat", "fry", "assemble", "serve")


class RecipeStep(WorkspaceScoped, db.Model):
    __tablename__ = "meal_recipe_steps"

    id = db.Column(db.Integer, primary_key=True)
    recipe_id = db.Column(db.Integer, db.ForeignKey("meal_recipes.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    recipe = db.relationship(Recipe, backref=db.backref(
        "steps", cascade="all, delete-orphan", passive_deletes=True,
        order_by="(RecipeStep.position, RecipeStep.id)"))
    group_id = db.Column(db.Integer, db.ForeignKey("meal_ingredient_groups.id", ondelete="SET NULL"),
                         nullable=True, index=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    kind = db.Column(db.String(20), nullable=False, default="prep")
    instruction = db.Column(db.Text, nullable=False)
    duration_minutes = db.Column(db.Integer, nullable=True)
    temperature_c = db.Column(db.Float, nullable=True)
    depends_on_id = db.Column(db.Integer, db.ForeignKey("meal_recipe_steps.id", ondelete="SET NULL"),
                              nullable=True)
    equipment = db.Column(db.String(200), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __str__(self):
        return self.instruction[:80]

    def __repr__(self):
        return f"<RecipeStep {self.id}>"
