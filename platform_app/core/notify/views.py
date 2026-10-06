"""Inbox pages: /notifications (list), mark one read, mark all read. Own rows only."""
from flask import Blueprint, redirect, render_template, request, url_for

from platform_app.core.auth.decorators import current_user_id, requires_role
from platform_app.core.extensions import db
from platform_app.core.notify import get_own_or_404, inbox_select, mark_all_read, mark_read, unread_count
from platform_app.core.ui import flash_ok, is_htmx
from platform_app.core.workspaces import current_workspace_id

bp = Blueprint("notify", __name__, url_prefix="/notifications")


@bp.get("/")
@requires_role("viewer")
def inbox():
    from platform_app.core.models import Notification
    show = request.args.get("show", "all")
    stmt = inbox_select(current_user_id(), current_workspace_id())
    if show == "unread":
        stmt = stmt.where(Notification.read_at.is_(None))
    rows = db.session.execute(stmt.order_by(Notification.id.desc()).limit(200)).scalars().all()
    return render_template("notify/inbox.html", notifications=rows, show=show,
                           unread=unread_count(current_user_id(), current_workspace_id()))


@bp.post("/<int:notification_id>/read")
@requires_role("viewer")
def read_one(notification_id):
    n = get_own_or_404(notification_id)
    mark_read(n)
    db.session.commit()
    if is_htmx():
        return render_template("notify/_row.html", n=n)
    return redirect(url_for("notify.inbox"))


@bp.post("/read-all")
@requires_role("viewer")
def read_all():
    count = mark_all_read(current_user_id(), current_workspace_id())
    db.session.commit()
    flash_ok(f"Marked {count} notification{'s' if count != 1 else ''} read.")
    return redirect(url_for("notify.inbox"))
