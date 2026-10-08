"""Owner-only admin panel (Flask-Admin) at /admin, for owners of the default workspace.

Core views live in core/admin/views/*.py, app views in apps/<name>/admin/*.py; each module
exposes `register(admin)` and is discovered automatically (the feature generator adds new modules here).
"""
import importlib
import os
import pkgutil

from flask import abort, flash, redirect, request, url_for
from flask_admin import Admin, AdminIndexView, expose
from flask_admin.actions import action
from flask_admin.babel import lazy_gettext, ngettext
from flask_admin.contrib.sqla import ModelView, tools
from flask_admin.form import SecureForm
from flask_admin.theme import Bootstrap4Theme
from flask_login import current_user

from platform_app.core.admin.converter import FloatModelConverter
from platform_app.core.extensions import db


def _owner_only() -> bool:
    # the admin panel spans every workspace, so it is limited to owners of the default workspace
    return current_user.is_authenticated and current_user.is_active and current_user.is_platform_owner


def _deny():
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
    abort(403, description="The admin panel is owner-only.")


class OwnerModelView(ModelView):
    """Base for every admin model view: owner-only, CSRF-protected forms, CSV export.

    ``model_form_converter`` adds a number field for SQLAlchemy Float columns.
    Flask-Admin 2.2 only converts Numeric, and SQLAlchemy 2.1 Float does not
    subclass Numeric, so those columns would otherwise be missing.
    """
    model_form_converter = FloatModelConverter
    form_base_class = SecureForm
    can_export = True
    export_types = ["csv"]
    can_view_details = True
    page_size = 20
    can_set_page_size = True
    extra_css = ["/static/css/admin.css"]

    def is_accessible(self):
        return _owner_only()

    def inaccessible_callback(self, name, **kwargs):
        return _deny()

    # Bulk delete (the list page's Delete action). Flask-Admin 2.2 passes the selected ids as
    # strings and SQLAlchemy 2.1 binds them as VARCHAR against an integer key, which Postgres
    # refuses (a 500; SQLite does not mind). Turn them into the key's type first and refuse the
    # whole request if any id is not one (rowid=abc). Rows still go one by one through
    # delete_model, so each view's on_model_delete guard runs per row; bulk_delete_order lets a
    # view pick the order (portfolio deletes sells before buys).
    def bulk_delete_order(self, rows):
        """Order the rows a bulk delete removes; default is the order the query returned."""
        return rows

    def _bulk_delete_keys(self, ids):
        """ids (strings from the form) as primary key values, or None if any is not valid."""
        pk = db.inspect(self.model).primary_key
        if len(pk) != 1:
            return tuple(ids)   # composite keys: Flask-Admin decodes these itself
        try:
            kind = pk[0].type.python_type
        except NotImplementedError:
            return tuple(ids)
        if kind is int:
            try:
                keys = tuple(int(i, 10) for i in ids)
            except (TypeError, ValueError):
                return None
            # outside a signed 64-bit key no row can match; refuse rather than send it to the DB
            return keys if all(-2**63 <= k < 2**63 for k in keys) else None
        return tuple(ids)

    @action("delete", lazy_gettext("Delete"), lazy_gettext("Are you sure you want to delete selected records?"))
    def action_delete(self, ids):
        keys = self._bulk_delete_keys(ids)
        if keys is None:
            flash("Nothing deleted: the selection had a value that is not a valid record id.", "error")
            return None
        session = self.session
        try:
            query = tools.get_query_for_ids(self.get_query(), self.model, keys)
            if self.fast_mass_delete:
                count = query.delete(synchronize_session=False)
            else:
                count = sum(1 for m in self.bulk_delete_order(query.all()) if self.delete_model(m))
            session.commit()
            flash(ngettext("Record was successfully deleted.", "%(count)s records were successfully deleted.",
                           count, count=count), "success")
        except Exception as ex:
            session.rollback()
            if not self.handle_view_exception(ex):
                raise
            flash(f"Failed to delete records. {ex}", "error")
        return None


class OwnerIndexView(AdminIndexView):
    extra_css = ["/static/css/admin.css"]

    def is_accessible(self):
        return _owner_only()

    def inaccessible_callback(self, name, **kwargs):
        return _deny()

    @expose("/")
    def index(self):
        from platform_app.core import registry as apps_registry
        models = sorted((m.class_ for m in db.Model.registry.mappers
                         if apps_registry.owned_by_enabled_app(m.class_)), key=lambda c: c.__tablename__)
        stats = [(cls.__tablename__, db.session.query(cls).count()) for cls in models]
        return self.render("admin/hello_index.html", stats=stats)


def init_admin(app):
    admin = Admin(app, name="Hello, DB admin", url="/admin",
                  index_view=OwnerIndexView(name="Overview", url="/admin"),
                  theme=Bootstrap4Theme(base_template="admin/hello_base.html", fluid=True))
    pkg_dir = os.path.join(os.path.dirname(__file__), "views")
    for m in sorted(pkgutil.iter_modules([pkg_dir]), key=lambda m: m.name):
        if not m.name.startswith("_"):
            importlib.import_module(f"{__name__}.views.{m.name}").register(admin)
    from platform_app.core import registry
    for register in registry.collect("admin", "register", registry.enabled_names(app)):
        register(admin)
    return admin
