"""Anonymous Brokerage pages. Every page reads only the current workspace's rows."""
from flask import Blueprint, render_template

from platform_app.core.auth.decorators import requires_role

bp = Blueprint("brokerage", __name__, url_prefix="/brokerage")


@bp.get("/")
@requires_role("viewer")
def home():
    return render_template("brokerage/home.html")
