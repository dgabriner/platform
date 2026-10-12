"""Greetings count card for the home dashboard."""
from flask import url_for

from platform_app.apps.demo.models import Greeting
from platform_app.core.extensions import db
from platform_app.core.home_cards import card


def build_home_card(user):
    href = url_for("demo.home")
    n = db.session.execute(
        db.select(db.func.count()).select_from(Greeting.scoped().subquery())).scalar() or 0
    if not n:
        return card("demo", "Greetings", href, "No greetings yet",
                    "Add a greeting on the greetings page.", empty=True)
    noun = "greeting" if n == 1 else "greetings"
    return card("demo", "Greetings", href, f"{n} {noun}", "Open the greetings page.")
