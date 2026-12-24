"""Follow-up schedule for one opportunity. In-app only."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class FollowUp(WorkspaceScoped, db.Model):
    __tablename__ = "opp_followups"

    id = db.Column(db.Integer, primary_key=True)
    opportunity_id = db.Column(db.Integer, db.ForeignKey("opp_opportunities.id", ondelete="CASCADE"),
                               nullable=False, index=True)
    due_on = db.Column(db.Date, nullable=False)
    note = db.Column(db.String(400), nullable=True)
    done = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    opportunity = db.relationship("Opportunity", backref=db.backref(
        "followups", cascade="all, delete-orphan", passive_deletes=True))

    def __repr__(self):
        return f"<FollowUp {self.id}>"
