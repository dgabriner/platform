"""Daily and weekly intelligence briefings with markdown export."""
from flask import Blueprint, Response, render_template, request

from platform_app.apps.worlddata.briefing import briefing_markdown, build_briefing
from platform_app.core.auth.decorators import requires_role

bp = Blueprint("worlddata_briefing", __name__, url_prefix="/worlddata/briefing")


@bp.get("/")
@requires_role("viewer")
def briefing_page():
    period = (request.args.get("period") or "daily").strip()
    if period not in ("daily", "weekly"):
        period = "daily"
    brief = build_briefing(period=period)
    return render_template("worlddata/briefing.html", brief=brief, period=period)


@bp.get("/export.md")
@requires_role("viewer")
def briefing_export():
    period = (request.args.get("period") or "daily").strip()
    if period not in ("daily", "weekly"):
        period = "daily"
    brief = build_briefing(period=period)
    body = briefing_markdown(brief)
    return Response(
        body, mimetype="text/markdown",
        headers={"Content-Disposition": f"attachment; filename=worlddata-{period}-briefing.md"})
