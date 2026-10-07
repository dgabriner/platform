"""Link from a thesis (and optional claim) to an existing core Series."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.apps.worlddata.models.claim import Claim

SERIES_LINK_ROLES = ("support", "weaken", "context")


class SeriesLink(WorkspaceScoped, db.Model):
    __tablename__ = "wd_series_links"

    id = db.Column(db.Integer, primary_key=True)
    thesis_id = db.Column(db.Integer, db.ForeignKey("wd_theses.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    thesis = db.relationship(Thesis, backref=db.backref("series_links", cascade="all, delete-orphan"))
    claim_id = db.Column(db.Integer, db.ForeignKey("wd_claims.id", ondelete="SET NULL"),
                         nullable=True, index=True)
    claim = db.relationship(Claim, backref=db.backref("series_links"))
    series_id = db.Column(db.Integer, db.ForeignKey("series.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    series = db.relationship("Series")
    role = db.Column(db.String(40), nullable=False, default="context")  # support | weaken | context
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def __repr__(self):
        return f"<SeriesLink {self.id} series={self.series_id}>"
