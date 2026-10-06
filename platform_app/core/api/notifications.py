"""/api/v1/notifications: the caller's in-app inbox in the current workspace.

Read: viewer + notifications:read. Mark read: viewer + notifications:write. A user only ever
sees their own notifications in the token's (or session's) workspace; anything else is 404.
Service accounts have no inbox (403). Nothing here sends anything outside the app.
"""
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate

from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import current_user_id, requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.notify import get_own_or_404, inbox_select, mark_all_read, mark_read, unread_count
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint("notifications_api", __name__, url_prefix="/api/v1/notifications",
                description="Your in-app inbox in the current workspace (viewer; token scopes: "
                            "notifications:read, notifications:write). In-app only.")


class NotificationSchema(Schema):
    id = fields.Integer()
    workspace_id = fields.Integer()
    kind = fields.String()
    title = fields.String()
    body = fields.String()
    url = fields.String(allow_none=True)
    alert_event_id = fields.Integer(allow_none=True)
    read = fields.Boolean(attribute="is_read")
    read_at = fields.DateTime(allow_none=True)
    created_at = fields.DateTime()


class InboxQuerySchema(Schema):
    unread = fields.Boolean(load_default=False, metadata={"description": "Only unread notifications"})
    limit = fields.Integer(load_default=50, validate=validate.Range(min=1, max=500))
    offset = fields.Integer(load_default=0, validate=validate.Range(min=0))


class CountSchema(Schema):
    unread = fields.Integer()


class MarkedSchema(Schema):
    marked = fields.Integer()


def _human_user_id():
    uid = current_user_id()
    if uid is None:
        abort(403, message="Service accounts have no inbox")
    return uid


@blp.get("")
@blp.doc(security=BEARER)
@blp.arguments(InboxQuerySchema, location="query")
@blp.response(200, NotificationSchema(many=True))
@requires_role("viewer")
@requires_scope("notifications:read")
def list_notifications(args):
    """Your notifications in the current workspace, newest first."""
    from platform_app.core.models import Notification
    stmt = inbox_select(_human_user_id(), current_workspace_id())
    if args["unread"]:
        stmt = stmt.where(Notification.read_at.is_(None))
    stmt = stmt.order_by(Notification.id.desc()).limit(args["limit"]).offset(args["offset"])
    return db.session.execute(stmt).scalars().all()


@blp.get("/unread-count")
@blp.doc(security=BEARER)
@blp.response(200, CountSchema)
@requires_role("viewer")
@requires_scope("notifications:read")
def get_unread_count():
    """How many of your notifications in the current workspace are unread."""
    return {"unread": unread_count(_human_user_id(), current_workspace_id())}


@blp.post("/<int:notification_id>/read")
@blp.doc(security=BEARER)
@blp.response(200, NotificationSchema)
@requires_role("viewer")
@requires_scope("notifications:write")
def read_notification(notification_id):
    """Mark one of your notifications read (idempotent)."""
    _human_user_id()
    n = get_own_or_404(notification_id)
    mark_read(n)
    db.session.commit()
    return n


@blp.post("/read-all")
@blp.doc(security=BEARER)
@blp.response(200, MarkedSchema)
@requires_role("viewer")
@requires_scope("notifications:write")
def read_all_notifications():
    """Mark all your notifications in the current workspace read."""
    marked = mark_all_read(_human_user_id(), current_workspace_id())
    db.session.commit()
    return {"marked": marked}
