"""Scenario shock: one factor move tied to a World Data thesis label (text only).

Portfolio does not import World Data. `thesis_label` is a domain or short title the user
types (oil_energy, rates). `factor` is the shock key (oil, rates). `change_pct` is the move:
oil +30 means the oil price is 30 percent higher; rates +1 means yields are 1 point higher.
"""
import math

from sqlalchemy.orm import validates

from platform_app.core.extensions import db
from platform_app.core.numbers import NotFiniteError, parse_finite
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow

CHANGE_MIN, CHANGE_MAX = -100.0, 500.0


def check_shock(factor, change_pct, thesis_label=None):
    """Normalize one shock. Raises ValueError with a message safe to show."""
    factor = (factor or "").strip().lower()
    if not factor or len(factor) > 80:
        raise ValueError("factor is required (for example oil or rates)")
    try:
        change = parse_finite(change_pct, field="change percent")
    except NotFiniteError as exc:
        raise ValueError("change percent must be a number") from exc
    if not math.isfinite(change) or not CHANGE_MIN <= change <= CHANGE_MAX:
        raise ValueError(f"change percent must be a finite number from {CHANGE_MIN:g} to {CHANGE_MAX:g}")
    label = (thesis_label or "").strip()
    if len(label) > 200:
        raise ValueError("thesis label must be at most 200 characters")
    return factor, change, (label or None)


class ScenarioShock(WorkspaceScoped, db.Model):
    __tablename__ = "pf_scenario_shocks"

    id = db.Column(db.Integer, primary_key=True)
    scenario_id = db.Column(db.Integer, db.ForeignKey("pf_scenarios.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    factor = db.Column(db.String(80), nullable=False)
    change_pct = db.Column(db.Float, nullable=False)
    thesis_label = db.Column(db.String(200), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    scenario = db.relationship("Scenario", backref=db.backref(
        "shocks", lazy="select", cascade="all, delete-orphan", passive_deletes=True,
        order_by="ScenarioShock.id"))

    @validates("factor", "change_pct", "thesis_label")
    def _validate(self, key, value):
        # Each field is checked on its own so a partial set still rejects garbage.
        if key == "factor":
            factor = (value or "").strip().lower()
            if not factor or len(factor) > 80:
                raise ValueError("factor is required (for example oil or rates)")
            return factor
        if key == "change_pct":
            try:
                change = parse_finite(value, field="change percent")
            except NotFiniteError as exc:
                raise ValueError("change percent must be a number") from exc
            if not math.isfinite(change) or not CHANGE_MIN <= change <= CHANGE_MAX:
                raise ValueError(
                    f"change percent must be a finite number from {CHANGE_MIN:g} to {CHANGE_MAX:g}")
            return change
        label = (value or "").strip()
        if len(label) > 200:
            raise ValueError("thesis label must be at most 200 characters")
        return label or None

    def __str__(self):
        return f"{self.factor} {self.change_pct:+g}%"

    def __repr__(self):
        return f"<ScenarioShock {self.id}>"
