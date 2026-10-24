"""Land Intelligence pages: /land/ (top list and workbench groups), /land/<id> (dossier),
/land/map and /land/compare. Read only over the snapshot file; no API, no export, no writes.
"""
import logging
from functools import wraps

from flask import Blueprint, abort, current_app, render_template, request
from flask_login import current_user

from platform_app.apps.land.access import in_land_workspace, land_workspace_id, user_may_view, via_token
from platform_app.apps.land.contract import GROUP_KEYS
from platform_app.apps.land.snapshot import (
    GROUP_TITLES, MAX_COMPARE, MAX_KEY_LENGTH, SORT_COLUMNS, SnapshotMissing, SnapshotUnsupported, open_snapshot,
)
from platform_app.core.extensions import login_manager
from platform_app.core.numbers import parse_finite

log = logging.getLogger(__name__)
bp = Blueprint("land", __name__, url_prefix="/land")


def land_access(fn):
    """LAND_WORKSPACE_ID set (else 404 for everyone), session login, the current workspace is
    that one, and a LAND_ALLOWED_ROLES role there. Tokens get 403 even with a good role."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if land_workspace_id() is None:
            abort(404)
        if via_token():
            abort(403, description="Land Intelligence is not available to API tokens.")
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        if not in_land_workspace():
            abort(403, description="Land Intelligence belongs to another workspace.")
        if not user_may_view(current_user):
            abort(403, description="Land Intelligence is limited to the roles in LAND_ALLOWED_ROLES.")
        return fn(*args, **kwargs)
    return wrapper


def with_snapshot(fn):
    """Open the snapshot for the view, or render the empty or unsupported page."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            snap = open_snapshot()
        except SnapshotMissing:
            return render_template("land/empty.html"), 200
        except SnapshotUnsupported:
            return render_template("land/unsupported.html"), 503
        with snap:
            return fn(snap, *args, **kwargs)
    return wrapper


@bp.after_request
def _land_headers(resp):
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


def _number_arg(name):
    raw = request.args.get(name, "").strip()
    if not raw:
        return None
    try:
        return parse_finite(raw, field=name)
    except ValueError:
        return None


def _text_arg(name, max_len=120):
    return (request.args.get(name) or "").strip()[:max_len] or None


def _common(snap, profile):
    return {"snap": snap, "profile": profile, "profiles": snap.profiles()}


@bp.get("/")
@land_access
@with_snapshot
def home(snap):
    profile = snap.pick_profile(request.args.get("profile"))
    if profile is None:
        return render_template("land/home.html", top=[], groups=[], filters={}, sort_columns=SORT_COLUMNS,
                               choices={}, **_common(snap, None))
    filters = {
        "sort": request.args.get("sort") if request.args.get("sort") in SORT_COLUMNS else "rank",
        "dir": "desc" if request.args.get("dir") == "desc" else "asc",
        "group": _text_arg("group"), "status": _text_arg("status"), "county": _text_arg("county"),
        "max_drive": _number_arg("max_drive"), "min_score": _number_arg("min_score"), "q": _text_arg("q"),
    }
    listed = snap.rows(profile, sort=filters["sort"], direction=filters["dir"], group=filters["group"],
                       status=filters["status"], county=filters["county"], max_drive=filters["max_drive"],
                       min_score=filters["min_score"], q=filters["q"])
    groups = {}
    for row in listed:
        groups.setdefault(row["group_key"], []).append(row)
    order = {g: i for i, g in enumerate(GROUP_KEYS)}
    grouped = [(key, GROUP_TITLES.get(key, key), rows)
               for key, rows in sorted(groups.items(), key=lambda kv: (order.get(kv[0], 99), str(kv[0])))]
    choices = {name: snap.distinct(profile, name) for name in ("group", "status", "county")}
    return render_template("land/home.html", top=snap.top(profile), groups=grouped, filters=filters,
                           sort_columns=SORT_COLUMNS, choices=choices, group_titles=GROUP_TITLES,
                           **_common(snap, profile))


@bp.get("/map")
@land_access
@with_snapshot
def map_view(snap):
    profile = snap.pick_profile(request.args.get("profile"))
    rows = snap.map_features(profile) if profile else []
    points = [{"name": r["name"], "lat": r["lat"], "lon": r["lon"]} for r in rows if r["visible"]]
    land_style, global_style = current_app.config.get("LAND_MAP_STYLE_URL"), current_app.config.get("MAP_STYLE_URL")
    style = land_style or global_style
    setting = ("LAND_MAP_STYLE_URL" if land_style else "MAP_STYLE_URL" if global_style
               else "LAND_MAP_STYLE_URL (or MAP_STYLE_URL)")
    return render_template("land/map.html", rows=rows, map_points=points, map_style_url=style,
                           map_style_setting=setting, group_titles=GROUP_TITLES, **_common(snap, profile))


@bp.get("/compare")
@land_access
@with_snapshot
def compare(snap):
    """Land's saved comparison sets (?set=<set_id>), or an ad hoc side by side (?ids=...)."""
    profile = snap.pick_profile(request.args.get("profile"))
    sets = snap.comparison_sets(profile) if profile else []
    wanted = _text_arg("set", 200)
    chosen = snap.comparison(wanted, profile) if profile and wanted else None
    values = request.args.getlist("ids")
    too_many = len(values) > MAX_COMPARE
    ids = []
    # Cut to MAX_COMPARE values before any lookup, so a long query string costs nothing.
    for value in values[:MAX_COMPARE]:
        # Keys are opaque. A value that is itself a key is used whole (it may hold commas);
        # otherwise it is a comma list. Repeat ids= to pass keys verbatim.
        value = value[:MAX_KEY_LENGTH * MAX_COMPARE]
        whole = value.strip()[:MAX_KEY_LENGTH]
        parts = [value] if profile and whole and snap.row(whole, profile) else value.split(",", MAX_COMPARE)
        for part in parts:
            part = part.strip()[:MAX_KEY_LENGTH]
            if part and part not in ids:
                ids.append(part)
    too_many = too_many or len(ids) > MAX_COMPARE
    ids = ids[:MAX_COMPARE]
    rows = snap.compare(ids, profile) if profile else []
    return render_template("land/compare.html", rows=rows, ids=ids, sets=sets, chosen=chosen,
                           wanted=wanted, too_many=too_many, max_compare=MAX_COMPARE,
                           **_common(snap, profile))


@bp.get("/<path:property_id>")  # keys are opaque: ':', spaces and '/' all reach this view
@land_access
@with_snapshot
def detail(snap, property_id):
    profile = snap.pick_profile(request.args.get("profile"))
    row = snap.row(property_id, profile) if profile else None
    if row is None:
        abort(404, description="That property is not in the current snapshot for this profile.")
    return render_template("land/detail.html", row=row, dossier=snap.dossier(property_id, profile),
                           **_common(snap, profile))
