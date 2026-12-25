"""Thesis: a claim-bearing workspace about a domain (e.g. oil and energy)."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow

THESIS_STATUSES = ("active", "watching", "retired")


class Thesis(WorkspaceScoped, db.Model):
    __tablename__ = "wd_theses"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    summary = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(40), nullable=False, default="active")
    domain = db.Column(db.String(80), nullable=True)  # e.g. oil_energy
    signal = db.Column(db.String(40), nullable=True)  # short stance; alerts fire when it changes
    confidence = db.Column(db.Integer, nullable=True)  # 0-100; null means unset
    next_review_at = db.Column(db.Date, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def __str__(self):
        return self.title

    def __repr__(self):
        return f"<Thesis {self.id}>"
