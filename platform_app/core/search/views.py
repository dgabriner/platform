"""/search?q= results page, grouped by app (P3.5). Viewer role or higher, current workspace."""
from flask import Blueprint, render_template, request

from platform_app.core.auth.decorators import requires_role
from platform_app.core.search import MIN_QUERY, PER_APP_LIMIT, normalize_query, search

bp = Blueprint("search", __name__, url_prefix="/search")


@bp.get("")
@requires_role("viewer")
def results():
    q = normalize_query(request.args.get("q"))
    too_short = 0 < len(q) < MIN_QUERY
    groups = search(q) if len(q) >= MIN_QUERY else []
    return render_template("search/results.html", q=q, groups=groups, too_short=too_short,
                           min_query=MIN_QUERY, per_source=PER_APP_LIMIT)
