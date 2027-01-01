"""Ashtanga Yoga (ashtanga app): series, ordered sequences and an asana library with Sanskrit and
English names, at /ashtanga/. Spec: docs/specs/ash1-ashtanga-module.md.

Reference content (series, sections, poses, illustrations, positions) is shared and read only here:
no workspace column, edited by the platform owner. Practice journals, custom sequences and
progress will be separate workspace scoped tables, behind `access.private_access`.
"""
from platform_app.core.manifest import AppManifest, NavItem

APP = AppManifest(
    name="ashtanga",
    title="Ashtanga",
    description="Ashtanga yoga series, ordered sequences and an asana library with Sanskrit and English names.",
    nav=[NavItem("Ashtanga", "ashtanga.home", login_required=True)],
    home_endpoint="ashtanga.home",
    order=160,
    table_prefix="ash_",
)


def _load():
    from platform_app.apps.ashtanga import content, extras
    counts = content.load_seed()
    counts.update(extras.load_extras())
    return content.created_totals(counts)


def seed():
    """`flask seed` and the browser smoke server: load the packaged draft content. Idempotent."""
    _load()


# There is deliberately no starter_data() hook. `flask starter-data` runs every app that has one by
# default, and the platform's tests pin that default to commodities and worlddata. Ashtanga loads with
# `flask ashtanga load` or the owner's Load button on /ashtanga/ (both call content.load_seed()).


def home_summary(user):
    from flask import url_for

    from platform_app.apps.ashtanga import queries
    from platform_app.core.home_cards import card
    href = url_for("ashtanga.home")
    summaries = queries.series_summaries()
    if not summaries:
        return card("ashtanga", "Ashtanga", href, "No content loaded yet",
                    "Run flask ashtanga load to load the series and the asana library.", empty=True)
    poses = queries.pose_count()
    s = len(summaries)
    return card("ashtanga", "Ashtanga", href,
                f"{s} series, {poses} {'pose' if poses == 1 else 'poses'}",
                "Sequences and the asana library. Draft content, schematic drawings.")
