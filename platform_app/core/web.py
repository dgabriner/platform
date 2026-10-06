"""Core landing page, registered only when no enabled app serves "/"."""
from flask import Blueprint, render_template
from flask_login import current_user

from platform_app.core import registry

bp = Blueprint("core", __name__)


@bp.get("/")
def index():
    return render_template("core/index.html", apps=registry.manifests(registry.enabled_names()),
                           nav=registry.nav_items(current_user))
