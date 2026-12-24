"""Underwriting scenario for one property. Several scenarios may exist per property."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class UnderwriteScenario(WorkspaceScoped, db.Model):
    __tablename__ = "re_scenarios"

    id = db.Column(db.Integer, primary_key=True)
    property_id = db.Column(db.Integer, db.ForeignKey("re_properties.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    name = db.Column(db.String(200), nullable=False)
    financing_kind = db.Column(db.String(20), nullable=False, default="conventional")
    purchase_price = db.Column(db.Float, nullable=True)
    down_payment_pct = db.Column(db.Float, nullable=True)
    loan_rate_pct = db.Column(db.Float, nullable=True)
    loan_term_years = db.Column(db.Integer, nullable=True)
    closing_cost = db.Column(db.Float, nullable=True)
    rehab_cost = db.Column(db.Float, nullable=True)
    tax_annual = db.Column(db.Float, nullable=True)
    insurance_annual = db.Column(db.Float, nullable=True)
    utilities_monthly = db.Column(db.Float, nullable=True)
    opex_monthly = db.Column(db.Float, nullable=True)
    rent_monthly = db.Column(db.Float, nullable=True)
    vacancy_pct = db.Column(db.Float, nullable=True)
    capex_annual = db.Column(db.Float, nullable=True)
    hold_years = db.Column(db.Integer, nullable=True)
    resale_price = db.Column(db.Float, nullable=True)
    selling_cost_pct = db.Column(db.Float, nullable=True)
    target_coc_pct = db.Column(db.Float, nullable=True)
    target_dscr = db.Column(db.Float, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    property = db.relationship("Property", passive_deletes=True)
