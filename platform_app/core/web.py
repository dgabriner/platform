"""Core landing page. `bp` serves it at "/" only when no enabled app serves "/" and no enabled
app claims the site root (manifest site_root=True); `homebase_bp` always serves it at /homebase."""
from flask import Blueprint, render_template
from flask_login import current_user

from platform_app.core import registry
from platform_app.core.auth.settings import hidden_apps_for

bp = Blueprint("core", __name__)
homebase_bp = Blueprint("homebase", __name__)


@bp.get("/")
def index():
    return _landing()


@homebase_bp.get("/homebase")
def homebase():
    return _landing()


def _landing():
    hidden = hidden_apps_for(current_user)
    apps = [m for m in registry.manifests(registry.enabled_names()) if m.name not in hidden]
    nav = [item for item in registry.nav_items(current_user) if item["app"] not in hidden]
    signed_in = bool(current_user.is_authenticated)
    return render_template(
        "core/index.html",
        apps=apps,
        nav=nav,
        signed_in=signed_in,
    )
