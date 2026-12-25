"""Leftover lots (meal_leftovers) from a cooked recipe, planned later as meals."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.meals.models.recipe import Recipe

LOCATIONS = ("pantry", "fridge", "freezer")


class Leftover(WorkspaceScoped, db.Model):
    __tablename__ = "meal_leftovers"

    id = db.Column(db.Integer, primary_key=True)
    recipe_id = db.Column(db.Integer, db.ForeignKey("meal_recipes.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    recipe = db.relationship(Recipe, backref=db.backref(
        "leftovers", cascade="all, delete-orphan", passive_deletes=True))
    servings = db.Column(db.Float, nullable=False)
    location = db.Column(db.String(20), nullable=False, default="fridge")
    stored_on = db.Column(db.Date, nullable=True)
    expires_on = db.Column(db.Date, nullable=True)
    note = db.Column(db.String(200), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def __str__(self):
        return f"{self.servings:g} servings {self.recipe}"

    def __repr__(self):
        return f"<Leftover {self.id}>"
