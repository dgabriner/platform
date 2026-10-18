"""Core landing page, registered only when no enabled app serves "/"."""
from flask import Blueprint, render_template
from flask_login import current_user

from platform_app.core import registry
from platform_app.core.auth.settings import hidden_apps_for

bp = Blueprint("core", __name__)


@bp.get("/")
def index():
    hidden = hidden_apps_for(current_user)
    apps = [m for m in registry.manifests(registry.enabled_names()) if m.name not in hidden]
    nav = [item for item in registry.nav_items(current_user) if item["app"] not in hidden]
    return render_template("core/index.html", apps=apps, nav=nav)
