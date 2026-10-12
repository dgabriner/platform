"""C8 foods from USDA FoodData Central (meal_foods) and their tracked nutrients (meal_nutrients).

A food is loaded from FDC JSON (a checked-in or downloaded file, or the live lookup when it is
switched on). Foundation, SR Legacy and Survey amounts are FDC's per 100 g values. Branded
amounts are per the labeled serving and are not rescaled to 100 g. When 208 is missing, the
loader stores an Atwater kcal factor as 208. `portions` keeps FDC's household measures (label,
amount, gram weight) for converting cups, spoons and pieces to grams at the edge.
"""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow

STORE_SECTIONS = ("produce", "bakery", "meat", "dairy", "pantry", "frozen", "other")
SOURCES = ("fdc_file", "fdc_live")


class Food(WorkspaceScoped, db.Model):
    __tablename__ = "meal_foods"
    __table_args__ = (db.UniqueConstraint("workspace_id", "fdc_id", name="uq_meal_foods_workspace_id_fdc_id"),)

    id = db.Column(db.Integer, primary_key=True)
    fdc_id = db.Column(db.Integer, nullable=True, index=True)
    description = db.Column(db.String(300), nullable=False)
    data_type = db.Column(db.String(40), nullable=True)
    category = db.Column(db.String(120), nullable=True)
    store_section = db.Column(db.String(20), nullable=False, default="other")
    portions = db.Column(db.JSON, nullable=True)  # [{"label": "cup", "amount": 1.0, "grams": 192.0}]
    source = db.Column(db.String(20), nullable=False, default="fdc_file")
    publication_date = db.Column(db.String(20), nullable=True)
    fetched_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    nutrients = db.relationship("Nutrient", back_populates="food", cascade="all, delete-orphan",
                                passive_deletes=True, order_by="Nutrient.number")

    def per_100g(self) -> dict:
        """{FDC nutrient number: stored amount}. Per 100 g for Foundation, SR Legacy and Survey;
        per labeled serving for branded foods."""
        return {n.number: n.amount for n in self.nutrients}

    def __str__(self):
        return self.description

    def __repr__(self):
        return f"<Food {self.id} fdc={self.fdc_id}>"


class Nutrient(WorkspaceScoped, db.Model):
    __tablename__ = "meal_nutrients"
    __table_args__ = (db.UniqueConstraint("food_id", "number", name="uq_meal_nutrients_food_id_number"),)

    id = db.Column(db.Integer, primary_key=True)
    food_id = db.Column(db.Integer, db.ForeignKey("meal_foods.id", ondelete="CASCADE"), nullable=False, index=True)
    food = db.relationship(Food, back_populates="nutrients")
    number = db.Column(db.String(10), nullable=False)        # FDC nutrient number, e.g. "208" energy
    fdc_nutrient_id = db.Column(db.Integer, nullable=True)   # FDC nutrient id, e.g. 1008
    name = db.Column(db.String(120), nullable=False)
    unit = db.Column(db.String(20), nullable=False)          # kcal, g, mg
    amount = db.Column(db.Float, nullable=False)             # per 100 g, or per serving when branded

    def __str__(self):
        return f"{self.name} {self.amount:g} {self.unit}/100 g"

    def __repr__(self):
        return f"<Nutrient {self.number} of food {self.food_id}>"
