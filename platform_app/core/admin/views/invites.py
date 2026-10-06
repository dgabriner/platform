"""Workspace invites (owner-only, like the rest of /admin).

Invites are created on a dedicated page that shows the link exactly once (in the response body,
never in a flash message or the session). They cannot be edited; unused ones can be revoked.
"""
from flask import flash, request, url_for
from flask_admin import expose
from flask_admin.actions import action
from flask_login import current_user

from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db
from platform_app.core.models import WORKSPACE_ROLES, Workspace
from platform_app.core.models.invite import Invite


class InviteAdmin(OwnerModelView):
    can_create = False      # use "New invite" (shows the link once)
    can_edit = False
    can_delete = False      # revoke instead, so the audit trail stays
    can_view_details = True
    list_template = "admin/invite_list.html"
    column_list = ("id", "prefix", "workspace", "role", "email", "status", "expires_at", "used_at", "used_by",
                   "revoked_at", "created_by", "created_at")
    column_exclude_list = ("token_hash",)
    column_details_exclude_list = ("token_hash",)
    column_export_exclude_list = ("token_hash",)
    column_filters = ("workspace_id", "role", "used_at", "revoked_at", "expires_at")
    column_searchable_list = ("prefix", "email")
    column_default_sort = ("id", True)
    column_formatters = {"prefix": lambda v, c, m, p: f"{m.prefix}...", "status": lambda v, c, m, p: m.status}

    @action("revoke", "Revoke", "Revoke the selected unused invites?")
    def action_revoke(self, ids):
        from platform_app.core.invites import revoke_invite
        rows = db.session.execute(db.select(Invite).where(Invite.id.in_([int(i) for i in ids]))).scalars().all()
        for inv in rows:
            revoke_invite(inv)
        db.session.commit()
        flash(f"Revoked {sum(1 for r in rows if r.revoked_at)} invite(s).", "success")

    @expose("/new-invite/", methods=("GET", "POST"))
    def issue_view(self):
        from flask_admin.form import SecureForm

        from platform_app.core.invites import InviteError, create_invite
        owner = current_user._get_current_object()
        owned = [m.workspace for m in owner.memberships if m.role == "owner"]
        csrf_form = SecureForm(request.form if request.method == "POST" else None)
        ctx = {"workspaces": owned, "roles": list(reversed(WORKSPACE_ROLES)), "error": None, "invite": None,
               "link": None, "form": request.form, "csrf_form": csrf_form}
        if request.method == "POST":
            if not csrf_form.validate():
                ctx["error"] = "Missing or invalid CSRF token; reload the page."
                return self.render("admin/invite_issue.html", **ctx), 400
            ws = db.session.get(Workspace, request.form.get("workspace", type=int) or 0)
            try:
                inv, token = create_invite(ws, request.form.get("role", "viewer"), owner,
                                           expires=request.form.get("expires") or "7d",
                                           email=request.form.get("email"))
                db.session.commit()
            except InviteError as exc:
                db.session.rollback()
                ctx["error"] = str(exc)
                return self.render("admin/invite_issue.html", **ctx), 400
            ctx.update(invite=inv, link=url_for("auth.accept_invite", token=token, _external=True))
            return self.render("admin/invite_issue.html", **ctx), 201, {"Cache-Control": "no-store"}
        return self.render("admin/invite_issue.html", **ctx)


def register(admin):
    admin.add_view(InviteAdmin(Invite, db.session, name="Invites", endpoint="admin_invites"))
