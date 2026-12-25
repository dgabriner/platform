"""Per-property acquisition desk: favorite, tags, contacts, follow-up, drive-time method."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class Desk(WorkspaceScoped, db.Model):
    __tablename__ = "re_desks"
    __table_args__ = (db.UniqueConstraint("property_id", name="uq_re_desks_property_id"),)

    id = db.Column(db.Integer, primary_key=True)
    property_id = db.Column(db.Integer, db.ForeignKey("re_properties.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    favorite = db.Column(db.Boolean, nullable=False, default=False)
    tags = db.Column(db.String(400), nullable=True)
    contact_name = db.Column(db.String(200), nullable=True)
    contact_phone = db.Column(db.String(40), nullable=True)
    contact_email = db.Column(db.String(200), nullable=True)
    follow_up_on = db.Column(db.Date, nullable=True)
    drive_method = db.Column(db.String(20), nullable=True)
    straight_line_miles = db.Column(db.Float, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    property = db.relationship("Property", passive_deletes=True)
