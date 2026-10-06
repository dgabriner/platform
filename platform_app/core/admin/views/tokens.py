"""Service accounts and scoped API tokens (owner-only, like the rest of /admin).

Tokens cannot be edited. They are issued on a dedicated page that shows the plaintext exactly
once (in the response body, never in a flash message or the session), and revoked with a list
action.
"""
from flask import flash, request
from flask_admin import expose
from flask_admin.actions import action
from flask_login import current_user
from wtforms import SelectField, validators

from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db
from platform_app.core.models import ApiToken, ServiceAccount
from platform_app.core.models.api_token import SERVICE_ACCOUNT_CEILINGS


class ServiceAccountAdmin(OwnerModelView):
    column_list = ("id", "name", "workspace", "role_ceiling", "disabled", "created_by", "created_at")
    column_filters = ("workspace_id", "role_ceiling", "disabled")
    column_searchable_list = ("name",)
    column_default_sort = ("id", False)
    form_columns = ("name", "workspace", "role_ceiling", "disabled")
    form_overrides = {"role_ceiling": SelectField}
    form_args = {"role_ceiling": {"choices": [(r, r.title()) for r in SERVICE_ACCOUNT_CEILINGS]},
                 "workspace": {"validators": [validators.DataRequired()]}}
    can_delete = False  # disable instead, so token history stays readable

    def on_model_change(self, form, model, is_created):
        if model.role_ceiling not in SERVICE_ACCOUNT_CEILINGS:
            raise validators.ValidationError("Unknown role ceiling.")
        if is_created:
            model.created_by = current_user._get_current_object()
        with db.session.no_autoflush:
            stmt = db.select(ServiceAccount).filter(ServiceAccount.workspace_id == model.workspace.id,
                                                   ServiceAccount.name == model.name)
            if model.id is not None:
                stmt = stmt.where(ServiceAccount.id != model.id)
            if db.session.execute(stmt).scalar() is not None:
                raise validators.ValidationError("A service account with that name exists in this workspace.")


class ApiTokenAdmin(OwnerModelView):
    can_create = False      # use "Issue token" (shows the plaintext once)
    can_edit = False
    can_delete = False      # revoke instead
    can_view_details = True
    list_template = "admin/token_list.html"
    column_list = ("id", "prefix", "name", "service_account", "user", "workspace", "scopes", "expires_at",
                   "last_used_at", "revoked_at", "created_at")
    column_exclude_list = ("token_hash",)
    column_details_exclude_list = ("token_hash",)
    column_export_exclude_list = ("token_hash",)
    column_filters = ("workspace_id", "service_account_id", "user_id", "revoked_at", "expires_at")
    column_searchable_list = ("prefix", "name")
    column_default_sort = ("id", True)
    column_formatters = {"prefix": lambda v, c, m, p: f"{m.prefix}..."}

    @action("revoke", "Revoke", "Revoke the selected tokens? Clients using them get 401 at once.")
    def action_revoke(self, ids):
        from platform_app.core.auth.tokens import revoke_token
        rows = db.session.execute(db.select(ApiToken).where(ApiToken.id.in_([int(i) for i in ids]))).scalars().all()
        for t in rows:
            revoke_token(t)
        db.session.commit()
        flash(f"Revoked {len(rows)} token(s).", "success")

    @expose("/issue/", methods=("GET", "POST"))
    def issue_view(self):
        from platform_app.core.auth.tokens import TokenError, issue_token
        from platform_app.core.scopes import enabled_scopes
        accounts = db.session.execute(db.select(ServiceAccount).filter_by(disabled=False)
                                      .order_by(ServiceAccount.name)).scalars().all()
        from flask_admin.form import SecureForm
        csrf_form = SecureForm(request.form if request.method == "POST" else None)
        ctx = {"accounts": accounts, "scopes": enabled_scopes(), "error": None, "token": None, "plaintext": None,
               "form": request.form, "csrf_form": csrf_form}
        if request.method == "POST":
            if not csrf_form.validate():
                ctx["error"] = "Missing or invalid CSRF token; reload the page."
                return self.render("admin/token_issue.html", **ctx), 400
            sa = db.session.get(ServiceAccount, request.form.get("service_account", type=int) or 0)
            scopes = request.form.getlist("scopes") + [
                s for s in request.form.get("extra_scopes", "").split(",") if s.strip()]
            try:
                if sa is None:
                    raise TokenError("Pick a service account")
                tok, plaintext = issue_token(scopes=scopes, expires=request.form.get("expires") or "90d",
                                             service_account=sa, name=request.form.get("name", ""),
                                             created_by=current_user._get_current_object())
                db.session.commit()
            except TokenError as exc:
                db.session.rollback()
                ctx["error"] = str(exc)
                return self.render("admin/token_issue.html", **ctx), 400
            ctx.update(token=tok, plaintext=plaintext)
            # shown once: in this response only, never cached, never flashed or stored in the session
            return self.render("admin/token_issue.html", **ctx), 201, {"Cache-Control": "no-store"}
        return self.render("admin/token_issue.html", **ctx)


def register(admin):
    admin.add_view(ServiceAccountAdmin(ServiceAccount, db.session, name="Service accounts",
                                       endpoint="admin_service_accounts"))
    admin.add_view(ApiTokenAdmin(ApiToken, db.session, name="API tokens", endpoint="admin_api_tokens"))
