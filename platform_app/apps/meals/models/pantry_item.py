"""C8 pantry (meal_pantry_items): grams of a food already at home, subtracted from the shopping
list. One row per food and workspace."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.meals.models.food import Food


class PantryItem(WorkspaceScoped, db.Model):
    __tablename__ = "meal_pantry_items"
    __table_args__ = (db.UniqueConstraint("workspace_id", "food_id", name="uq_meal_pantry_items_workspace_id_food_id"),)

    id = db.Column(db.Integer, primary_key=True)
    food_id = db.Column(db.Integer, db.ForeignKey("meal_foods.id", ondelete="CASCADE"), nullable=False, index=True)
    food = db.relationship(Food)
    grams = db.Column(db.Float, nullable=False)
    note = db.Column(db.String(200), nullable=True)
    location = db.Column(db.String(20), nullable=False, default="pantry")
    purchased_on = db.Column(db.Date, nullable=True)
    expires_on = db.Column(db.Date, nullable=True)
    leftover = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def __str__(self):
        return f"{self.grams:g} g {self.food}"

    def __repr__(self):
        return f"<PantryItem {self.id}>"
