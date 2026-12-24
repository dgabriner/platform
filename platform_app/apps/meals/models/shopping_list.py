"""C8 saved shopping lists (meal_shopping_lists, meal_shopping_items). A list is built from a
week's plan: grams summed per food across recipes, pantry grams subtracted. Items can be checked
off while shopping; rebuilding keeps the checks of items whose amount did not grow."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.meals.models.food import Food


class ShoppingList(WorkspaceScoped, db.Model):
    __tablename__ = "meal_shopping_lists"
    __table_args__ = (db.UniqueConstraint("workspace_id", "week_start",
                                          name="uq_meal_shopping_lists_workspace_id_week_start"),)

    id = db.Column(db.Integer, primary_key=True)
    week_start = db.Column(db.Date, nullable=False)
    built_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    items = db.relationship("ShoppingItem", back_populates="shopping_list", cascade="all, delete-orphan",
                            passive_deletes=True, order_by="(ShoppingItem.position, ShoppingItem.id)")

    def __str__(self):
        return f"Shopping list, week of {self.week_start}"

    def __repr__(self):
        return f"<ShoppingList {self.id} {self.week_start}>"


class ShoppingItem(WorkspaceScoped, db.Model):
    __tablename__ = "meal_shopping_items"

    id = db.Column(db.Integer, primary_key=True)
    list_id = db.Column(db.Integer, db.ForeignKey("meal_shopping_lists.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    shopping_list = db.relationship(ShoppingList, back_populates="items")
    food_id = db.Column(db.Integer, db.ForeignKey("meal_foods.id", ondelete="SET NULL"), nullable=True, index=True)
    food = db.relationship(Food)
    name = db.Column(db.String(300), nullable=False)
    store_section = db.Column(db.String(20), nullable=False, default="other")
    needed_grams = db.Column(db.Float, nullable=False, default=0.0)
    pantry_grams = db.Column(db.Float, nullable=False, default=0.0)
    buy_grams = db.Column(db.Float, nullable=False, default=0.0)
    checked = db.Column(db.Boolean, nullable=False, default=False)
    checked_at = db.Column(db.DateTime, nullable=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    package_grams = db.Column(db.Float, nullable=True)
    estimated_price = db.Column(db.Float, nullable=True)
    store_name = db.Column(db.String(80), nullable=True)

    def __str__(self):
        return f"{self.buy_grams:g} g {self.name}"

    def __repr__(self):
        return f"<ShoppingItem {self.id}>"
