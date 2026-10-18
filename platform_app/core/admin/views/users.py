from wtforms import PasswordField, SelectField, validators

from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db
from platform_app.core.models import WORKSPACE_ROLES, User


class UserAdmin(OwnerModelView):
    # users.role is the legacy pre-workspace role (kept, unread); roles live in Memberships
    column_list = ("id", "email", "name", "active", "created_at", "last_login_at")
    column_searchable_list = ("email", "name")
    column_filters = ("active", "created_at", "last_login_at")
    column_default_sort = ("id", False)
    column_exclude_list = ("password_hash", "api_token_hash", "role")
    column_details_exclude_list = ("password_hash", "api_token_hash")
    column_export_exclude_list = ("password_hash", "api_token_hash", "role")
    form_columns = ("email", "name", "active", "default_workspace_role", "new_password")
    form_extra_fields = {
        "default_workspace_role": SelectField(
            "Role in the default workspace", choices=[("", "(no change / not a member)")]
            + [(r, r.title()) for r in reversed(WORKSPACE_ROLES)], default="",
            description="Other workspaces: use Memberships."),
        "new_password": PasswordField("New password", [validators.Optional(), validators.Length(min=8)],
                                      description="Leave blank to keep the current password."),
    }

    def on_model_change(self, form, model, is_created):
        from platform_app.core.workspaces import ensure_default_workspace, membership, owner_count, set_membership
        model.email = (model.email or "").strip().lower()
        if form.new_password.data:
            if is_created:
                model.set_password(form.new_password.data)
            else:
                model.change_password(form.new_password.data)
        elif is_created:
            raise validators.ValidationError("A password is required for new users.")
        role = form.default_workspace_role.data
        if role:
            ws = ensure_default_workspace()
            current = membership(model, ws)
            if current is not None and current.role == "owner" and role != "owner" and owner_count(ws, current) == 0:
                raise validators.ValidationError("The default workspace needs at least one owner.")
            set_membership(model, ws, role)


def register(admin):
    admin.add_view(UserAdmin(User, db.session, name="Users", endpoint="admin_users"))
