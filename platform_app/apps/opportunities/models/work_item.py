"""Application workbench item: requirement, checklist, document, budget or draft."""
from sqlalchemy.orm import validates

from platform_app.apps.opportunities.rules import WORK_KINDS, WORK_STATUSES, check_choice
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class WorkItem(WorkspaceScoped, db.Model):
    __tablename__ = "opp_work_items"

    id = db.Column(db.Integer, primary_key=True)
    opportunity_id = db.Column(db.Integer, db.ForeignKey("opp_opportunities.id", ondelete="CASCADE"),
                               nullable=False, index=True)
    kind = db.Column(db.String(40), nullable=False, default="checklist")
    title = db.Column(db.String(200), nullable=False)
    body = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(40), nullable=False, default="open")
    due_on = db.Column(db.Date, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    opportunity = db.relationship("Opportunity", backref=db.backref(
        "work_items", cascade="all, delete-orphan", passive_deletes=True))

    @validates("kind")
    def _kind(self, _key, value):
        return check_choice(value, WORK_KINDS, "work item kind")

    @validates("status")
    def _status(self, _key, value):
        return check_choice(value, WORK_STATUSES, "work item status")

    def __str__(self):
        return self.title

    def __repr__(self):
        return f"<WorkItem {self.id} {self.kind}>"
