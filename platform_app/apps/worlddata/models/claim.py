"""Claim or falsifier under a thesis."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.worlddata.models.thesis import Thesis

CLAIM_KINDS = ("claim", "falsifier")
CLAIM_EFFECTS = ("support", "weaken", "watch")


class Claim(WorkspaceScoped, db.Model):
    __tablename__ = "wd_claims"

    id = db.Column(db.Integer, primary_key=True)
    thesis_id = db.Column(db.Integer, db.ForeignKey("wd_theses.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    thesis = db.relationship(Thesis, backref=db.backref("claims", cascade="all, delete-orphan"))
    text = db.Column(db.Text, nullable=False)
    kind = db.Column(db.String(40), nullable=False, default="claim")  # claim | falsifier
    expected_effect = db.Column(db.String(40), nullable=False, default="watch")
    sort_order = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def __str__(self):
        return (self.text or "")[:60]

    def __repr__(self):
        return f"<Claim {self.id}>"
