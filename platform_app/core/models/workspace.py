"""Workspaces (tenants) and memberships.

A user can belong to several workspaces, each with one role from WORKSPACE_ROLES. Feature data
carries a `workspace_id` (use the WorkspaceScoped mixin) and is always queried through the current
workspace (see platform_app.core.workspaces).
"""
from sqlalchemy import select
from sqlalchemy.orm import declared_attr

from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

WORKSPACE_ROLES = ("viewer", "member", "admin", "owner")  # lowest -> highest; higher includes lower
DEFAULT_WORKSPACE_SLUG = "default"


class Workspace(db.Model):
    __tablename__ = "workspaces"

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(64), nullable=False, unique=True)
    name = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    memberships = db.relationship("Membership", back_populates="workspace", cascade="all, delete-orphan",
                                  passive_deletes=True)

    @property
    def is_default(self) -> bool:
        return self.slug == DEFAULT_WORKSPACE_SLUG

    def __str__(self):
        return self.name or self.slug

    def __repr__(self):
        return f"<Workspace {self.slug}>"


class Membership(db.Model):
    __tablename__ = "memberships"
    __table_args__ = (db.UniqueConstraint("user_id", "workspace_id"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    workspace_id = db.Column(db.Integer, db.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False,
                             index=True)
    role = db.Column(db.String(20), nullable=False, default="viewer")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    workspace = db.relationship("Workspace", back_populates="memberships")
    user = db.relationship("User", backref=db.backref("memberships", cascade="all, delete-orphan",
                                                      passive_deletes=True, order_by="Membership.id"))

    def __repr__(self):
        return f"<Membership user={self.user_id} workspace={self.workspace_id} {self.role}>"


def _insert_workspace_id(context):
    """Column default for WorkspaceScoped.workspace_id: the request's current workspace if one was
    resolved, else the default workspace (CLI, seed, jobs). Code should still set it explicitly."""
    from platform_app.core.workspaces import resolved_workspace_id
    ws_id = resolved_workspace_id()
    if ws_id is not None:
        return ws_id
    return context.connection.execute(
        select(Workspace.id).where(Workspace.slug == DEFAULT_WORKSPACE_SLUG)).scalar()


class WorkspaceScoped:
    """Mixin for workspace-owned rows: adds workspace_id (FK, indexed, NOT NULL) and query helpers.

        class Note(WorkspaceScoped, db.Model): ...
        Note.scoped()              # select(Note) limited to the current workspace
        Note.get_scoped_or_404(id) # 404 unless the row belongs to the current workspace
    """

    @declared_attr
    def workspace_id(cls):
        # No ON DELETE: a workspace that still owns rows cannot be deleted by accident.
        return db.Column(db.Integer, db.ForeignKey("workspaces.id"), nullable=False, index=True,
                         default=_insert_workspace_id)

    @declared_attr
    def workspace(cls):
        return db.relationship("Workspace")

    @classmethod
    def scoped(cls):
        from platform_app.core.workspaces import scoped_select
        return scoped_select(cls)

    @classmethod
    def get_scoped_or_404(cls, item_id, description=None):
        from platform_app.core.workspaces import get_scoped_or_404
        return get_scoped_or_404(cls, item_id, description)
