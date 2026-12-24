"""Market reference points shown on the market page (for example the latest RGGI auction price).

Each row carries its source, link and the date the number refers to, and the page shows all three: these
are public reference figures, not quotes from the brokerage. Rows are loaded by
`flask brokerage seed-market` and can be removed with `flask brokerage clear-samples --yes`.
"""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class MarketRef(WorkspaceScoped, db.Model):
    __tablename__ = "brk_market_refs"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    region = db.Column(db.String(20), nullable=False, default="OTHER")
    energy_type = db.Column(db.String(30), nullable=False, default="other", index=True)
    value = db.Column(db.Float, nullable=True)
    value_text = db.Column(db.String(60), nullable=True)   # for ranges such as "4 to 7"
    unit = db.Column(db.String(30), nullable=False, default="")
    as_of = db.Column(db.String(40), nullable=False)        # "2026-12-03" or "Q3 2026": shown as written
    source = db.Column(db.String(160), nullable=False)
    url = db.Column(db.String(500), nullable=True)
    confidence = db.Column(db.String(10), nullable=False, default="medium")
    note = db.Column(db.String(300), nullable=True)
    sort_order = db.Column(db.Integer, nullable=False, default=100)
    is_sample = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __repr__(self):
        return f"<MarketRef {self.name} {self.value} {self.unit} {self.as_of}>"
