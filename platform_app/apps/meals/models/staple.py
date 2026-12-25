"""Reusable staple lists (meal_staple_lists, meal_staple_items)."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.meals.models.food import Food


class StapleList(WorkspaceScoped, db.Model):
    __tablename__ = "meal_staple_lists"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    notes = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    items = db.relationship("StapleItem", back_populates="staple_list", cascade="all, delete-orphan",
                            passive_deletes=True, order_by="StapleItem.id")

    def __str__(self):
        return self.name

    def __repr__(self):
        return f"<StapleList {self.id}>"


class StapleItem(WorkspaceScoped, db.Model):
    __tablename__ = "meal_staple_items"

    id = db.Column(db.Integer, primary_key=True)
    list_id = db.Column(db.Integer, db.ForeignKey("meal_staple_lists.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    staple_list = db.relationship(StapleList, back_populates="items")
    food_id = db.Column(db.Integer, db.ForeignKey("meal_foods.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    food = db.relationship(Food)
    grams = db.Column(db.Float, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __str__(self):
        return f"{self.grams:g} g {self.food}"

    def __repr__(self):
        return f"<StapleItem {self.id}>"
