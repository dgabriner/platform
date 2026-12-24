"""Saved search or personalized view for one workspace."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class SavedSearch(WorkspaceScoped, db.Model):
    __tablename__ = "opp_saved_searches"
    __table_args__ = (
        db.UniqueConstraint("workspace_id", "name", name="uq_opp_saved_searches_workspace_name"),
    )

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    view_key = db.Column(db.String(40), nullable=True)
    query = db.Column(db.String(200), nullable=True)
    kinds = db.Column(db.String(400), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def __str__(self):
        return self.name

    def __repr__(self):
        return f"<SavedSearch {self.id}>"
