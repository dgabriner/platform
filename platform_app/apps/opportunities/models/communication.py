"""Local communications history. Rows are notes only. Nothing is sent."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class Communication(WorkspaceScoped, db.Model):
    __tablename__ = "opp_communications"

    id = db.Column(db.Integer, primary_key=True)
    opportunity_id = db.Column(db.Integer, db.ForeignKey("opp_opportunities.id", ondelete="CASCADE"),
                               nullable=False, index=True)
    happened_on = db.Column(db.Date, nullable=True)
    channel = db.Column(db.String(40), nullable=False, default="note")
    direction = db.Column(db.String(40), nullable=False, default="note")
    summary = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    opportunity = db.relationship("Opportunity", backref=db.backref(
        "communications", cascade="all, delete-orphan", passive_deletes=True))

    def __repr__(self):
        return f"<Communication {self.id}>"
