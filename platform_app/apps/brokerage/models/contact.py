"""A broker's private contact book (name plus phone). Nobody but the owner sees it."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class Contact(WorkspaceScoped, db.Model):
    __tablename__ = "brk_contacts"
    __table_args__ = (db.UniqueConstraint("owner_id", "phone_e164", name="uq_brk_contacts_owner_phone"),)

    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    phone_e164 = db.Column(db.String(20), nullable=False)
    company = db.Column(db.String(160), nullable=True)
    notes = db.Column(db.String(500), nullable=True)
    is_sample = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    owner = db.relationship("Member")

    def __repr__(self):
        return f"<Contact {self.id} of member {self.owner_id}>"
