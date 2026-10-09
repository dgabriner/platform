"""Shortlist card for the home dashboard."""
from flask import url_for

from platform_app.apps.realestate.models.property import Property
from platform_app.core.example import looks_like_example
from platform_app.core.extensions import db
from platform_app.core.home_cards import card


def build_home_card(user):
    href = url_for("realestate.home")
    rows = db.session.execute(Property.scoped().limit(500)).scalars().all()
    if not rows:
        return card("realestate", "Real Estate Watch", href, "No properties yet",
                    "Add a listing or parcel to start a shortlist.", empty=True)
    watching = sum(1 for p in rows if p.status == "watching")
    example = any(looks_like_example(p.name, p.notes, p.address) for p in rows)
    noun = "property" if len(rows) == 1 else "properties"
    detail = f"{watching} watching"
    if example:
        detail += ". Example rows from the demo seed, not live listings."
    return card("realestate", "Real Estate Watch", href, f"{len(rows)} {noun}", detail,
                example=example)
