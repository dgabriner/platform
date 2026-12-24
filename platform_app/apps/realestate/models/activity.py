"""Acquisition activity: follow-ups, deadlines, inspection notes. Nothing is sent."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow

ACTIVITY_KINDS = ("note", "follow_up", "inspection", "deadline", "offer_plan")


class Activity(WorkspaceScoped, db.Model):
    __tablename__ = "re_activities"

    id = db.Column(db.Integer, primary_key=True)
    property_id = db.Column(db.Integer, db.ForeignKey("re_properties.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    kind = db.Column(db.String(20), nullable=False, default="note")
    body = db.Column(db.String(500), nullable=False)
    due_on = db.Column(db.Date, nullable=True)
    done = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    property = db.relationship("Property", passive_deletes=True)
