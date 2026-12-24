"""Configurable opportunity category in one workspace."""
from sqlalchemy.orm import validates

from platform_app.apps.opportunities.rules import KINDS, check_choice
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class Category(WorkspaceScoped, db.Model):
    __tablename__ = "opp_categories"
    __table_args__ = (
        db.UniqueConstraint("workspace_id", "code", name="uq_opp_categories_workspace_code"),
    )

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(40), nullable=False)
    label = db.Column(db.String(120), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    @validates("code")
    def _code(self, _key, value):
        return check_choice(value, KINDS, "category")

    def __str__(self):
        return self.label

    def __repr__(self):
        return f"<Category {self.code}>"
