"""Editable recipe weight for a bakery cost panel (SourFlour by default).

`weight` is in the linked commodity's unit (cwt of flour, lb of butter). Cost is
weight times the stored series price. This is not a basket index weight.
"""
import math

from sqlalchemy.orm import validates

from platform_app.core.extensions import db
from platform_app.core.numbers import NotFiniteError, parse_finite
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow

RECIPE_NAME = "SourFlour"
WEIGHT_MAX = 1_000_000.0


def check_weight(value):
    """A finite weight above 0 and at most WEIGHT_MAX."""
    try:
        weight = parse_finite(value, field="weight")
    except NotFiniteError as exc:
        raise ValueError("weight must be a number") from exc
    if not math.isfinite(weight) or weight <= 0 or weight > WEIGHT_MAX:
        raise ValueError(f"weight must be a positive number up to {WEIGHT_MAX:g}")
    return weight


class RecipeLine(WorkspaceScoped, db.Model):
    __tablename__ = "cmd_recipe_lines"

    id = db.Column(db.Integer, primary_key=True)
    recipe_name = db.Column(db.String(80), nullable=False, default=RECIPE_NAME)
    ingredient_name = db.Column(db.String(80), nullable=False)
    commodity_id = db.Column(db.Integer, db.ForeignKey("cmd_commodities.id", ondelete="SET NULL"),
                             nullable=True, index=True)
    weight = db.Column(db.Float, nullable=False)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    commodity = db.relationship("Commodity")

    @validates("recipe_name")
    def _validate_recipe(self, key, value):
        value = (value or "").strip()
        if not value or len(value) > 80:
            raise ValueError("recipe name is required")
        return value

    @validates("ingredient_name")
    def _validate_ingredient(self, key, value):
        value = (value or "").strip()
        if not value or len(value) > 80:
            raise ValueError("ingredient name is required")
        return value

    @validates("weight")
    def _validate_weight(self, key, value):
        return check_weight(value)

    def __str__(self):
        return f"{self.ingredient_name} {self.weight:g}"

    def __repr__(self):
        return f"<RecipeLine {self.id}>"
