"""Land Intelligence (land app): a read only view of the California Land Intelligence snapshot.

The box exports a SQLite view model (schema version 1) that lands at LAND_SNAPSHOT_PATH. These
pages render, sort and filter its exported values; nothing is scored here and nothing is
written. No platform.db tables, no API, no export. See docs/specs/land-view.md.
"""
from platform_app.core.manifest import AppManifest, NavItem

APP = AppManifest(
    name="land",
    title="Land Intelligence",
    description="Read only California land research from the Land Intelligence snapshot.",
    # Like the other apps the nav entry shows to signed in users; the pages check
    # LAND_ALLOWED_ROLES. (NavItem roles= calls has_role while error pages render, which fails
    # on a refused workspace, so it is not used here.)
    nav=[NavItem("Land", "land.home", login_required=True)],
    home_endpoint="land.home",
    order=140,
    table_prefix="land_",
)


def home_visible(user):
    """Show the home card only to allowed roles, and only when a usable snapshot exists."""
    from platform_app.apps.land.access import user_may_view
    from platform_app.apps.land.snapshot import snapshot_exists, snapshot_summary
    return user_may_view(user) and snapshot_exists() and snapshot_summary() is not None


def home_summary(user):
    from flask import url_for

    from platform_app.apps.land.snapshot import snapshot_summary
    from platform_app.core.home_cards import card
    s = snapshot_summary()
    if s is None:
        return None
    noun = "property" if s["properties"] == 1 else "properties"
    return card("land", "Land Intelligence", url_for("land.home"), f"{s['properties']} {noun}",
                f"Data as of {s['generated_at_pt']}, CLI {s['cli_short_sha']}. Read only.")
