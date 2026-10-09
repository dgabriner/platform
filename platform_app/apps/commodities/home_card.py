"""Weekly mover card for the home dashboard."""
from flask import url_for

from platform_app.apps.commodities.weekly import build_weekly_movers_payload
from platform_app.core.example import looks_like_example
from platform_app.core.home_cards import card
from platform_app.core.workspaces import current_workspace_id


def build_home_card(user):
    home = url_for("commodities.home")
    ws = current_workspace_id()
    movers = build_weekly_movers_payload(ws)["movers"] if ws is not None else []
    if not movers:
        return card("commodities", "Commodities", home, "No movers yet",
                    "Watch a commodity and link a series to see a weekly change.", empty=True)
    top = movers[0]
    example = looks_like_example(top.get("name"))
    change = top.get("change_pct")
    metric = "No weekly change" if change is None else f"{change:+.2f}%"
    detail = f"{top['name']} over the last 7 days"
    if example:
        detail += ". Example series from the demo seed, not a live market."
    return card("commodities", "Commodities", url_for("commodities.weekly"), metric, detail,
                example=example)
