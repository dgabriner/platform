"""Forecast tied to a thesis: explicit prediction, horizon, probability, resolution."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.worlddata.models.thesis import Thesis

FORECAST_OUTCOMES = ("pending", "hit", "miss", "void")


class Forecast(WorkspaceScoped, db.Model):
    __tablename__ = "wd_forecasts"

    id = db.Column(db.Integer, primary_key=True)
    thesis_id = db.Column(db.Integer, db.ForeignKey("wd_theses.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    thesis = db.relationship(Thesis, backref=db.backref("forecasts", cascade="all, delete-orphan"))
    prediction = db.Column(db.Text, nullable=False)
    horizon_end = db.Column(db.Date, nullable=False)
    probability = db.Column(db.Float, nullable=True)  # 0-1; parse_finite on input
    range_low = db.Column(db.Float, nullable=True)
    range_high = db.Column(db.Float, nullable=True)
    assumptions = db.Column(db.Text, nullable=True)
    invalidation = db.Column(db.Text, nullable=True)
    resolution_criteria = db.Column(db.Text, nullable=True)
    review_on = db.Column(db.Date, nullable=True)
    outcome = db.Column(db.String(40), nullable=False, default="pending")
    actual_note = db.Column(db.Text, nullable=True)
    resolved_at = db.Column(db.DateTime, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def __repr__(self):
        return f"<Forecast {self.id} {self.outcome}>"
