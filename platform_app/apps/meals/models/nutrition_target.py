"""Configurable nutrition targets (meal_nutrition_targets) for training, rest or default days.

These are planning ranges for a household cook, not medical advice.
"""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow

DAY_KINDS = ("default", "training", "rest", "endurance")
FUELING = ("none", "pre", "during", "post")


class NutritionTarget(WorkspaceScoped, db.Model):
    __tablename__ = "meal_nutrition_targets"
    __table_args__ = (db.UniqueConstraint("workspace_id", "day_kind", "person_label",
                                          name="uq_meal_nutrition_targets_ws_kind_person"),)

    id = db.Column(db.Integer, primary_key=True)
    day_kind = db.Column(db.String(20), nullable=False, default="default")
    person_label = db.Column(db.String(80), nullable=False, default="household")
    kcal_min = db.Column(db.Float, nullable=True)
    kcal_max = db.Column(db.Float, nullable=True)
    protein_g = db.Column(db.Float, nullable=True)
    carb_g = db.Column(db.Float, nullable=True)
    fat_g = db.Column(db.Float, nullable=True)
    fiber_g = db.Column(db.Float, nullable=True)
    sodium_mg = db.Column(db.Float, nullable=True)
    notes = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def __str__(self):
        return f"{self.person_label} {self.day_kind}"

    def __repr__(self):
        return f"<NutritionTarget {self.id} {self.day_kind}>"


class DayKind(WorkspaceScoped, db.Model):
    """Marks one calendar day as training, rest or endurance for target selection."""
    __tablename__ = "meal_day_kinds"
    __table_args__ = (db.UniqueConstraint("workspace_id", "day", name="uq_meal_day_kinds_workspace_id_day"),)

    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.Date, nullable=False)
    kind = db.Column(db.String(20), nullable=False, default="default")
    notes = db.Column(db.String(200), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __str__(self):
        return f"{self.day} {self.kind}"

    def __repr__(self):
        return f"<DayKind {self.day} {self.kind}>"
