"""Immutable snapshot of a thesis at a point in its history."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.worlddata.models.thesis import Thesis


class ThesisVersion(WorkspaceScoped, db.Model):
    __tablename__ = "wd_thesis_versions"
    __table_args__ = (
        db.UniqueConstraint(
            "workspace_id", "thesis_id", "version",
            name="uq_wd_thesis_versions_workspace_thesis_version",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    thesis_id = db.Column(db.Integer, db.ForeignKey("wd_theses.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    thesis = db.relationship(Thesis, backref=db.backref("versions", cascade="all, delete-orphan"))
    version = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    summary = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(40), nullable=False)
    domain = db.Column(db.String(80), nullable=True)
    signal = db.Column(db.String(40), nullable=True)
    confidence = db.Column(db.Integer, nullable=True)
    note = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __repr__(self):
        return f"<ThesisVersion {self.thesis_id} v{self.version}>"
