"""Manual purchase prices (meal_food_prices). No Commodities import."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.meals.models.food import Food


class FoodPrice(WorkspaceScoped, db.Model):
    __tablename__ = "meal_food_prices"

    id = db.Column(db.Integer, primary_key=True)
    food_id = db.Column(db.Integer, db.ForeignKey("meal_foods.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    food = db.relationship(Food)
    store_name = db.Column(db.String(80), nullable=True)
    package_grams = db.Column(db.Float, nullable=False)
    price = db.Column(db.Float, nullable=False)
    purchased_on = db.Column(db.Date, nullable=True)
    note = db.Column(db.String(200), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def unit_price_per_g(self):
        if not self.package_grams:
            return None
        return self.price / self.package_grams

    def __str__(self):
        return f"{self.price:g} / {self.package_grams:g} g {self.food}"

    def __repr__(self):
        return f"<FoodPrice {self.id}>"
