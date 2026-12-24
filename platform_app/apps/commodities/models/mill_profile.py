"""Saved mill versus commercial flour assumptions for one workspace."""
from sqlalchemy.orm import validates

from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.numbers import parse_finite
from platform_app.core.utils import utcnow


class MillProfile(WorkspaceScoped, db.Model):
    __tablename__ = "cmd_mill_profiles"
    __table_args__ = (db.UniqueConstraint("workspace_id", name="uq_cmd_mill_profiles_workspace_id"),)

    id = db.Column(db.Integer, primary_key=True)
    flour_lb_month = db.Column(db.Float, nullable=False, default=1000.0)
    extraction_rate = db.Column(db.Float, nullable=False, default=0.75)
    throughput_lb_hour = db.Column(db.Float, nullable=False, default=40.0)
    equipment_cost = db.Column(db.Float, nullable=False, default=8000.0)
    equipment_life_lb = db.Column(db.Float, nullable=False, default=200000.0)
    kwh_per_flour_lb = db.Column(db.Float, nullable=False, default=0.08)
    labor_hours_per_flour_lb = db.Column(db.Float, nullable=False, default=0.02)
    labor_rate = db.Column(db.Float, nullable=False, default=22.0)
    maintenance_per_flour_lb = db.Column(db.Float, nullable=False, default=0.03)
    transport_per_wheat_lb = db.Column(db.Float, nullable=False, default=0.04)
    wheat_price_per_lb = db.Column(db.Float, nullable=True)
    flour_price_per_lb = db.Column(db.Float, nullable=True)
    electricity_price_per_kwh = db.Column(db.Float, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    @validates(
        "flour_lb_month", "extraction_rate", "throughput_lb_hour", "equipment_cost",
        "equipment_life_lb", "kwh_per_flour_lb", "labor_hours_per_flour_lb", "labor_rate",
        "maintenance_per_flour_lb", "transport_per_wheat_lb", "wheat_price_per_lb",
        "flour_price_per_lb", "electricity_price_per_kwh",
    )
    def _num(self, key, value):
        if value is None:
            return None
        number = parse_finite(value, field=key, allow_negative=False)
        if key == "extraction_rate" and not (0 < number <= 1):
            raise ValueError("extraction_rate must be above 0 and at most 1")
        if key != "extraction_rate" and number <= 0 and key.endswith(("month", "hour", "cost", "lb", "rate", "kwh")):
            if key in {"wheat_price_per_lb", "flour_price_per_lb", "electricity_price_per_kwh"}:
                return number
            raise ValueError(f"{key} must be above 0")
        return number
