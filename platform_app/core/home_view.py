"""Workspace home at /home. The brand link stays on the first app (tests depend on it)."""
from flask import Blueprint, render_template
from flask_login import current_user

from platform_app.core.home_cards import home_brief, home_cards

bp = Blueprint("platform_home", __name__)


@bp.get("/home")
def home():
    signed_in = bool(current_user.is_authenticated)
    cards = home_cards(current_user if signed_in else None)
    return render_template(
        "core/home.html",
        cards=cards,
        brief=home_brief(cards, signed_in),
        signed_in=signed_in,
    )
