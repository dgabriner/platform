"""Cooking notes, ratings and experimental results (meal_recipe_notes)."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.meals.models.recipe import Recipe


class RecipeNote(WorkspaceScoped, db.Model):
    __tablename__ = "meal_recipe_notes"

    id = db.Column(db.Integer, primary_key=True)
    recipe_id = db.Column(db.Integer, db.ForeignKey("meal_recipes.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    recipe = db.relationship(Recipe, backref=db.backref(
        "cook_notes", cascade="all, delete-orphan", passive_deletes=True,
        order_by="RecipeNote.id.desc()"))
    version = db.Column(db.Integer, nullable=True)
    rating = db.Column(db.Integer, nullable=True)
    body = db.Column(db.Text, nullable=False)
    result = db.Column(db.String(40), nullable=True)
    cooked_on = db.Column(db.Date, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __str__(self):
        return self.body[:80]

    def __repr__(self):
        return f"<RecipeNote {self.id}>"
