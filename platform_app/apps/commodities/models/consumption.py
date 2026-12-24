"""Monthly use and inventory coverage for one commodity in a workspace."""
from sqlalchemy.orm import validates

from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.numbers import parse_finite
from platform_app.core.utils import utcnow


class Consumption(WorkspaceScoped, db.Model):
    __tablename__ = "cmd_consumption"
    __table_args__ = (
        db.UniqueConstraint("workspace_id", "commodity_id", name="uq_cmd_consumption_workspace_commodity"),
    )

    id = db.Column(db.Integer, primary_key=True)
    commodity_id = db.Column(db.Integer, db.ForeignKey("cmd_commodities.id", ondelete="CASCADE"),
                             nullable=False, index=True)
    monthly_qty = db.Column(db.Float, nullable=False)
    unit = db.Column(db.String(40), nullable=False)
    inventory_qty = db.Column(db.Float, nullable=False, default=0.0)
    purchase_every_days = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    commodity = db.relationship("Commodity")

    @validates("monthly_qty", "inventory_qty")
    def _qty(self, key, value):
        number = parse_finite(value, field=key, allow_negative=False)
        if key == "monthly_qty" and number <= 0:
            raise ValueError("monthly_qty must be above 0")
        return number
