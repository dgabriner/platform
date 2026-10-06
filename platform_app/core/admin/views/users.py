from wtforms import PasswordField, validators

from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db
from platform_app.core.models import ROLES, User


class UserAdmin(OwnerModelView):
    column_list = ("id", "email", "name", "role", "active", "created_at", "last_login_at")
    column_searchable_list = ("email", "name")
    column_filters = ("role", "active", "created_at", "last_login_at")
    column_default_sort = ("id", False)
    column_exclude_list = ("password_hash", "api_token_hash")
    column_details_exclude_list = ("password_hash", "api_token_hash")
    column_export_exclude_list = ("password_hash", "api_token_hash")
    form_columns = ("email", "name", "role", "active", "new_password")
    form_choices = {"role": [(r, r.title()) for r in ROLES]}
    form_extra_fields = {
        "new_password": PasswordField("New password", [validators.Optional(), validators.Length(min=8)],
                                      description="Leave blank to keep the current password."),
    }

    def on_model_change(self, form, model, is_created):
        model.email = (model.email or "").strip().lower()
        if form.new_password.data:
            model.set_password(form.new_password.data)
        elif is_created:
            raise validators.ValidationError("A password is required for new users.")


def register(admin):
    admin.add_view(UserAdmin(User, db.session, name="Users", endpoint="admin_users"))
