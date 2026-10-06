"""In-app notifications (P3.0): an inbox per user and workspace.

In-app only. Nothing here sends email, SMS, webhooks or any other outside message. The alert
evaluator writes notifications; pages and the API read them for the signed-in user in the
current workspace only.

    unread_count(user_id, workspace_id)
    mark_read(notification)            # idempotent
    mark_all_read(user_id, workspace_id)
"""
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow


def inbox_select(user_id, workspace_id):
    """select(Notification) for one user in one workspace (matches nothing without both)."""
    from sqlalchemy import false

    from platform_app.core.models import Notification
    stmt = db.select(Notification)
    if user_id is None or workspace_id is None:
        return stmt.where(false())
    return stmt.where(Notification.user_id == user_id, Notification.workspace_id == workspace_id)


def unread_count(user_id, workspace_id) -> int:
    from platform_app.core.models import Notification
    if user_id is None or workspace_id is None:
        return 0
    return db.session.execute(db.select(db.func.count(Notification.id)).where(
        Notification.user_id == user_id, Notification.workspace_id == workspace_id,
        Notification.read_at.is_(None))).scalar() or 0


def mark_read(notification) -> None:
    if notification.read_at is None:
        notification.read_at = utcnow()


def mark_all_read(user_id, workspace_id) -> int:
    from platform_app.core.models import Notification
    if user_id is None or workspace_id is None:
        return 0
    n = db.session.execute(db.update(Notification).where(
        Notification.user_id == user_id, Notification.workspace_id == workspace_id,
        Notification.read_at.is_(None)).values(read_at=utcnow())).rowcount
    return n


def get_own_or_404(notification_id):
    """The signed-in user's notification in the current workspace, else 404 (no existence leak)."""
    from flask import abort

    from platform_app.core.auth.decorators import current_user_id
    from platform_app.core.models import Notification
    from platform_app.core.workspaces import current_workspace_id
    n = db.session.get(Notification, notification_id)
    uid, ws = current_user_id(), current_workspace_id()
    if n is None or uid is None or ws is None or n.user_id != uid or n.workspace_id != ws:
        abort(404, description=f"Notification {notification_id} not found")
    return n


def init_notify(app):
    """Jinja global for the nav badge: unread notifications of the signed-in user here."""
    def nav_unread_count() -> int:
        from platform_app.core.auth.decorators import current_user_id
        from platform_app.core.workspaces import safe_current_workspace_id
        uid = current_user_id()
        return unread_count(uid, safe_current_workspace_id()) if uid else 0

    app.jinja_env.globals.update(nav_unread_count=nav_unread_count)
