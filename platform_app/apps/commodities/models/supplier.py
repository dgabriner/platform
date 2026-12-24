"""Supplier book for one workspace."""
from sqlalchemy.orm import validates

from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.numbers import parse_finite
from platform_app.core.utils import utcnow


class Supplier(WorkspaceScoped, db.Model):
    __tablename__ = "cmd_suppliers"
    __table_args__ = (db.UniqueConstraint("workspace_id", "name", name="uq_cmd_suppliers_workspace_id_name"),)

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    contact = db.Column(db.String(200), nullable=True)
    lead_time_days = db.Column(db.Integer, nullable=True)
    min_order_note = db.Column(db.String(200), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    quotes = db.relationship("SupplierQuote", back_populates="supplier", cascade="all, delete-orphan")

    @validates("name")
    def _name(self, _key, value):
        value = (value or "").strip()
        if not value or len(value) > 200:
            raise ValueError("supplier name is required")
        return value

    def __str__(self):
        return self.name


class SupplierQuote(WorkspaceScoped, db.Model):
    __tablename__ = "cmd_supplier_quotes"

    id = db.Column(db.Integer, primary_key=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey("cmd_suppliers.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    commodity_id = db.Column(db.Integer, db.ForeignKey("cmd_commodities.id", ondelete="SET NULL"),
                             nullable=True, index=True)
    quoted_on = db.Column(db.Date, nullable=False)
    package_qty = db.Column(db.Float, nullable=False)
    package_unit = db.Column(db.String(40), nullable=False)
    package_price = db.Column(db.Float, nullable=False)
    freight = db.Column(db.Float, nullable=False, default=0.0)
    currency = db.Column(db.String(8), nullable=False, default="USD")
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    supplier = db.relationship("Supplier", back_populates="quotes")
    commodity = db.relationship("Commodity")

    @validates("package_qty", "package_price", "freight")
    def _money(self, key, value):
        number = parse_finite(value, field=key, allow_negative=False)
        if key != "freight" and number <= 0:
            raise ValueError(f"{key} must be above 0")
        return number

    @validates("package_unit", "currency")
    def _text(self, key, value):
        value = (value or "").strip()
        if not value:
            raise ValueError(f"{key} is required")
        return value[:40] if key == "package_unit" else value[:8].upper()
