"""Organization profile and reusable facts. Confirmed data stays separate from estimates."""
from sqlalchemy.orm import validates

from platform_app.apps.opportunities.rules import FACT_CONFIDENCE, PROFILE_KINDS, check_choice
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class Profile(WorkspaceScoped, db.Model):
    __tablename__ = "opp_profiles"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    kind = db.Column(db.String(40), nullable=False, default="business")
    summary = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    facts = db.relationship("ProfileFact", back_populates="profile", cascade="all, delete-orphan",
                            passive_deletes=True)

    @validates("kind")
    def _kind(self, _key, value):
        return check_choice(value, PROFILE_KINDS, "profile kind")

    def __str__(self):
        return self.name

    def __repr__(self):
        return f"<Profile {self.id}>"


class ProfileFact(WorkspaceScoped, db.Model):
    __tablename__ = "opp_profile_facts"

    id = db.Column(db.Integer, primary_key=True)
    profile_id = db.Column(db.Integer, db.ForeignKey("opp_profiles.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    key = db.Column(db.String(120), nullable=False)
    value = db.Column(db.Text, nullable=False)
    confidence = db.Column(db.String(40), nullable=False, default="confirmed")
    sensitive = db.Column(db.Boolean, nullable=False, default=False)
    source = db.Column(db.String(200), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    profile = db.relationship("Profile", back_populates="facts")

    @validates("confidence")
    def _confidence(self, _key, value):
        return check_choice(value, FACT_CONFIDENCE, "fact confidence")

    def display_value(self, *, reveal_sensitive=False):
        if self.sensitive and not reveal_sensitive:
            return "[restricted]"
        return self.value

    def __repr__(self):
        return f"<ProfileFact {self.id} {self.key}>"
