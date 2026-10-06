"""Owner-only admin panel (Flask-Admin) at /admin, for owners of the default workspace.

Core views live in core/admin/views/*.py, app views in apps/<name>/admin/*.py; each module
exposes `register(admin)` and is discovered automatically (the feature generator adds new modules here).
"""
import importlib
import os
import pkgutil

from flask import abort, redirect, request, url_for
from flask_admin import Admin, AdminIndexView, expose
from flask_admin.contrib.sqla import ModelView
from flask_admin.form import SecureForm
from flask_admin.theme import Bootstrap4Theme
from flask_login import current_user

from platform_app.core.extensions import db


def _owner_only() -> bool:
    # the admin panel spans every workspace, so it is limited to owners of the default workspace
    return current_user.is_authenticated and current_user.is_active and current_user.is_platform_owner


def _deny():
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
    abort(403, description="The admin panel is owner-only.")


class OwnerModelView(ModelView):
    """Base for every admin model view: owner-only, CSRF-protected forms, CSV export."""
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
