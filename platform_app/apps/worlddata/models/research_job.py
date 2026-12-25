"""Auditable research job. Manifests are deterministic. Providers stay off."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.worlddata.models.thesis import Thesis

JOB_STATUSES = (
    "draft", "planned", "collecting", "extracting", "analyzing",
    "verifying", "reported", "monitoring", "blocked",
)
JOB_PROVIDERS = ("none",)


class ResearchJob(WorkspaceScoped, db.Model):
    __tablename__ = "wd_research_jobs"

    id = db.Column(db.Integer, primary_key=True)
    thesis_id = db.Column(db.Integer, db.ForeignKey("wd_theses.id", ondelete="SET NULL"),
                          nullable=True, index=True)
    thesis = db.relationship(Thesis, backref=db.backref("research_jobs"))
    question = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(40), nullable=False, default="draft")
    provider = db.Column(db.String(40), nullable=False, default="none")
    token_budget = db.Column(db.Integer, nullable=False, default=0)
    cost_budget_cents = db.Column(db.Integer, nullable=False, default=0)
    approval_required = db.Column(db.Boolean, nullable=False, default=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    manifest_json = db.Column(db.Text, nullable=False, default="{}")
    artifact_note = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def __repr__(self):
        return f"<ResearchJob {self.id} {self.status}>"
