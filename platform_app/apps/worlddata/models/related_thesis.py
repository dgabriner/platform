"""Directed related-thesis edge with a single role per (workspace, from, to) pair."""
from sqlalchemy.orm import validates

from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.worlddata.models.thesis import Thesis

RELATED_THESIS_ROLES = ("drives", "driven_by", "correlates", "hedges")


class RelatedThesis(WorkspaceScoped, db.Model):
    __tablename__ = "wd_related_theses"
    __table_args__ = (
        db.UniqueConstraint(
            "workspace_id", "from_thesis_id", "to_thesis_id",
            name="uq_wd_related_theses_workspace_from_to",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    from_thesis_id = db.Column(
        db.Integer, db.ForeignKey("wd_theses.id", ondelete="CASCADE"),
        nullable=False, index=True)
    to_thesis_id = db.Column(
        db.Integer, db.ForeignKey("wd_theses.id", ondelete="CASCADE"),
        nullable=False, index=True)
    role = db.Column(db.String(40), nullable=False, default="correlates")
    note = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    from_thesis = db.relationship(
        Thesis, foreign_keys=[from_thesis_id],
        backref=db.backref("related_from", passive_deletes=True))
    to_thesis = db.relationship(
        Thesis, foreign_keys=[to_thesis_id],
        backref=db.backref("related_to", passive_deletes=True))

    @validates("role")
    def _check_role(self, key, role):
        role = (role or "").strip()
        if role not in RELATED_THESIS_ROLES:
            raise ValueError(
                f"invalid related-thesis role {role!r}; "
                f"expected one of {RELATED_THESIS_ROLES}")
        return role

    def __repr__(self):
        return f"<RelatedThesis {self.id} {self.from_thesis_id}->{self.to_thesis_id} {self.role}>"
