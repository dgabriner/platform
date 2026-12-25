"""Recipe ingredient groups (meal_ingredient_groups): dough, sauce, garnish, levain."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.meals.models.recipe import Recipe


class IngredientGroup(WorkspaceScoped, db.Model):
    __tablename__ = "meal_ingredient_groups"

    id = db.Column(db.Integer, primary_key=True)
    recipe_id = db.Column(db.Integer, db.ForeignKey("meal_recipes.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    recipe = db.relationship(Recipe, backref=db.backref(
        "ingredient_groups", cascade="all, delete-orphan", passive_deletes=True,
        order_by="(IngredientGroup.position, IngredientGroup.id)"))
    name = db.Column(db.String(120), nullable=False)
    position = db.Column(db.Integer, nullable=False, default=0)
    notes = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __str__(self):
        return self.name

    def __repr__(self):
        return f"<IngredientGroup {self.id}>"
