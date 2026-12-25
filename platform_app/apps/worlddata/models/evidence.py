"""Evidence note on a thesis (optional claim): manual, news, or series note."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.apps.worlddata.models.claim import Claim

EVIDENCE_SOURCE_TYPES = ("manual", "news", "series_note")
EVIDENCE_STANCES = ("support", "weaken", "neutral")
EPISTEMIC_KINDS = ("observed_fact", "reported_claim", "interpretation", "forecast")
CREDIBILITY_LEVELS = ("high", "medium", "low", "unknown")
REVIEW_STATUSES = ("pending", "accepted", "rejected")


class Evidence(WorkspaceScoped, db.Model):
    __tablename__ = "wd_evidence"

    id = db.Column(db.Integer, primary_key=True)
    thesis_id = db.Column(db.Integer, db.ForeignKey("wd_theses.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    thesis = db.relationship(Thesis, backref=db.backref("evidence", cascade="all, delete-orphan"))
    claim_id = db.Column(db.Integer, db.ForeignKey("wd_claims.id", ondelete="SET NULL"),
                         nullable=True, index=True)
    claim = db.relationship(Claim, backref=db.backref("evidence"))
    source_type = db.Column(db.String(40), nullable=False, default="manual")
    title = db.Column(db.String(300), nullable=False)
    body = db.Column(db.Text, nullable=True)
    url = db.Column(db.String(1000), nullable=True)
    stance = db.Column(db.String(40), nullable=False, default="neutral")
    observed_at = db.Column(db.DateTime, nullable=True)
    published_at = db.Column(db.DateTime, nullable=True)
    source_name = db.Column(db.String(200), nullable=True)
    epistemic_kind = db.Column(db.String(40), nullable=False, default="interpretation")
    credibility = db.Column(db.String(40), nullable=False, default="unknown")
    review_status = db.Column(db.String(40), nullable=False, default="accepted")
    review_note = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def __str__(self):
        return self.title

    def __repr__(self):
        return f"<Evidence {self.id}>"
