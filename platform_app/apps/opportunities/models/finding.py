"""Research finding awaiting human review. Accepting it does not change the opportunity."""
from sqlalchemy.orm import validates

from platform_app.apps.opportunities.rules import (
    FINDING_CONFIDENCE,
    REVIEW_STATUSES,
    check_choice,
    check_source_url,
)
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class Finding(WorkspaceScoped, db.Model):
    __tablename__ = "opp_findings"

    id = db.Column(db.Integer, primary_key=True)
    opportunity_id = db.Column(db.Integer, db.ForeignKey("opp_opportunities.id", ondelete="CASCADE"),
                               nullable=True, index=True)
    source_id = db.Column(db.Integer, db.ForeignKey("opp_sources.id", ondelete="SET NULL"),
                          nullable=True, index=True)
    title = db.Column(db.String(200), nullable=False)
    body = db.Column(db.Text, nullable=False)
    citation = db.Column(db.String(1000), nullable=True)
    confidence = db.Column(db.String(40), nullable=False, default="low")
    as_of = db.Column(db.Date, nullable=True)
    review_status = db.Column(db.String(40), nullable=False, default="pending")
    provider = db.Column(db.String(80), nullable=False, default="local")
    proposed_field = db.Column(db.String(80), nullable=True)
    proposed_value = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    opportunity = db.relationship("Opportunity", backref=db.backref(
        "findings", cascade="all, delete-orphan", passive_deletes=True))

    @validates("confidence")
    def _confidence(self, _key, value):
        return check_choice(value, FINDING_CONFIDENCE, "finding confidence")

    @validates("review_status")
    def _review(self, _key, value):
        return check_choice(value, REVIEW_STATUSES, "review status")

    @validates("citation")
    def _citation(self, _key, value):
        if not value:
            return None
        return check_source_url(value)

    def __repr__(self):
        return f"<Finding {self.id} {self.review_status}>"
