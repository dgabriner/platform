"""Workspaces and memberships (owner-only, like the rest of /admin)."""
import re

from wtforms import SelectField, validators

from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db
from platform_app.core.models import WORKSPACE_ROLES, Membership, Workspace


class WorkspaceAdmin(OwnerModelView):
    column_list = ("id", "slug", "name", "created_at")
    column_searchable_list = ("slug", "name")
    column_default_sort = ("id", False)
    form_columns = ("slug", "name")

    def on_model_change(self, form, model, is_created):
        model.slug = (model.slug or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", model.slug) or model.slug.isdigit():
            raise validators.ValidationError("Slug: lowercase letters, digits and dashes, not only digits.")

    def on_model_delete(self, model):
        from platform_app.core.workspaces import rows_in_workspace
        if model.is_default:
            raise validators.ValidationError("The default workspace cannot be deleted.")
        rows = rows_in_workspace(model)
        if rows:
            raise validators.ValidationError(
                "Workspace still owns data (" + ", ".join(f"{t}: {n}" for t, n in rows.items()) + ").")


class MembershipAdmin(OwnerModelView):
    column_list = ("id", "user", "workspace", "role", "created_at")
    column_filters = ("role", "workspace_id", "user_id")
    column_searchable_list = ("role",)
    column_default_sort = ("id", False)
    form_columns = ("user", "workspace", "role")
    form_overrides = {"role": SelectField}
    form_args = {"role": {"choices": [(r, r.title()) for r in reversed(WORKSPACE_ROLES)],
                          "validators": [validators.InputRequired()]}}

    def _last_owner(self, model, new_role=None) -> bool:
        from platform_app.core.workspaces import owner_count
        state = db.inspect(model)
        old_role = state.attrs.role.history.deleted[0] if state.attrs.role.history.deleted else model.role
        old_ws = state.attrs.workspace.history.deleted[0] if state.attrs.workspace.history.deleted else model.workspace
        leaving = old_role == "owner" and (new_role != "owner" or old_ws is not model.workspace)
        return leaving and old_ws is not None and owner_count(old_ws, model) == 0

    def on_model_change(self, form, model, is_created):
        if model.role not in WORKSPACE_ROLES:
            raise validators.ValidationError("Unknown role.")
        if not is_created and self._last_owner(model, model.role):
            raise validators.ValidationError("A workspace needs at least one owner.")
        with db.session.no_autoflush:  # do not flush (and so find) the row being saved
            stmt = db.select(Membership).filter(Membership.user_id == model.user.id,
                                                Membership.workspace_id == model.workspace.id)
            if model.id is not None:
                stmt = stmt.where(Membership.id != model.id)
            dup = db.session.execute(stmt).scalar()
        if dup is not None:
            raise validators.ValidationError("That user is already a member of this workspace.")

    def on_model_delete(self, model):
        from platform_app.core.workspaces import owner_count
        if model.role == "owner" and owner_count(model.workspace, model) == 0:
            raise validators.ValidationError("A workspace needs at least one owner.")


def register(admin):
    admin.add_view(WorkspaceAdmin(Workspace, db.session, name="Workspaces", endpoint="admin_workspaces"))
    admin.add_view(MembershipAdmin(Membership, db.session, name="Memberships", endpoint="admin_memberships"))
