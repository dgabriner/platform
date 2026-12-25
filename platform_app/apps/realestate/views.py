"""Real Estate Watch pages: property CRUD with HTMX; deal calculator vs shortlist median;
C7 watch areas, tracker sheet CSV import and recent changes."""
from flask import Blueprint, current_app, redirect, render_template, request, url_for

from platform_app.apps.realestate import STATUSES
from platform_app.apps.realestate.changes import queue_change_alerts
from platform_app.apps.realestate.deals import shortlist_deals
from platform_app.apps.realestate.listings import HUNT_QUERY, apply_listing_query, listing_filters
from platform_app.apps.realestate.models.change import Change
from platform_app.apps.realestate.models.property import KINDS, LISTING_STATUSES, Property
from platform_app.apps.realestate.models.watch_area import WatchArea, check_area
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import (
    bool_field, flash_error, flash_ok, form_str, htmx_redirect, optional_float, optional_int,
    require_write,
)
from platform_app.core.workspaces import current_workspace_id
from platform_app.apps.realestate import export as csv_export

bp = Blueprint("realestate", __name__, url_prefix="/realestate")


def _status_choices():
    from platform_app.apps.realestate.pipeline import STATUS_LABELS
    return [(s, STATUS_LABELS.get(s, s)) for s in STATUSES]


def _parse_property():
    name = form_str("name", required=True)
    status = form_str("status") or "new"
    if status not in STATUSES:
        raise ValueError("invalid status")
    address = form_str("address")
    county = form_str("county")
    state = form_str("state", max_len=40)
    price = optional_float("price")
    acreage = optional_float("acreage")
    latitude = optional_float("latitude")
    longitude = optional_float("longitude")
    listing_url = form_str("listing_url", max_len=1000)
    down_payment_pct = optional_float("down_payment_pct")
    loan_rate_pct = optional_float("loan_rate_pct")
    loan_term_years = optional_int("loan_term_years")
    notes = form_str("notes", max_len=5000)
    data = dict(name=name, status=status, address=address, county=county, state=state,
                price=price, acreage=acreage, latitude=latitude, longitude=longitude,
                listing_url=listing_url, down_payment_pct=down_payment_pct,
                loan_rate_pct=loan_rate_pct, loan_term_years=loan_term_years, notes=notes)
    # C7 fields: only read when the form has them, so older forms keep the stored values.
    if "kind" in request.form:
        kind = form_str("kind") or "listing"
        if kind not in KINDS:
            raise ValueError("invalid kind")
        data["kind"] = kind
    if "listing_status" in request.form:
        ls = form_str("listing_status") or None
        if ls is not None and ls not in LISTING_STATUSES:
            raise ValueError("invalid listing status")
        data["listing_status"] = ls
    if "apn" in request.form:
        data["apn"] = form_str("apn", max_len=40)
    if "drive_minutes" in request.form:
        drive_minutes = optional_int("drive_minutes")
        if drive_minutes is not None and (drive_minutes < 0 or drive_minutes > 24 * 60):
            raise ValueError("drive time must be from 0 to 1440 minutes")
        data["drive_minutes"] = drive_minutes
    return data


def _kind_choices():
    return [(k, k) for k in KINDS]


def _listing_status_choices():
    return [("", "unknown")] + [(s, s.replace("_", " ")) for s in LISTING_STATUSES]


@bp.get("/")
@requires_role("viewer")
def home():
    from platform_app.apps.realestate.geo import properties_in_area
    from platform_app.apps.realestate.import_sheet import MAX_IMPORT_ROWS, MAX_UPLOAD_BYTES
    rows = db.session.execute(Property.scoped().order_by(Property.id.desc()).limit(500)).scalars().all()
    areas = db.session.execute(WatchArea.scoped().order_by(WatchArea.name, WatchArea.id)
                               .limit(50)).scalars().all()
    area_counts = {a.id: len(properties_in_area(a)) for a in areas}
    selected, distances = None, {}
    area_id = request.args.get("area", type=int)
    if area_id is not None:
        selected = WatchArea.get_scoped_or_404(area_id, f"Watch area {area_id} not found")
        hits = properties_in_area(selected)
        distances = {p.id: d for p, d in hits}
        listed = [p for p, _ in hits]
    else:
        order = {s: i for i, s in enumerate(STATUSES)}
        listed = sorted(rows, key=lambda p: order.get(p.status, len(order)))
    filters = listing_filters(request.args)
    listed = apply_listing_query(listed, filters)
    counts = {s: sum(1 for p in rows if p.status == s) for s in STATUSES}
    map_style = current_app.config.get("MAP_STYLE_URL")
    points = [{"name": p.name, "lat": p.latitude, "lon": p.longitude}
              for p in listed if p.latitude is not None and p.longitude is not None]
    deals = shortlist_deals(rows)
    changes = db.session.execute(Change.scoped().where(Change.kind != "created")
                                 .order_by(Change.id.desc()).limit(10)).scalars().all()
    from platform_app.apps.realestate.workbench_views import workbench_home_context
    extra = workbench_home_context(rows)
    return render_template("realestate/home.html", properties=listed, counts=counts,
                           can_write=require_write(), status_choices=_status_choices(),
                           kind_choices=_kind_choices(), listing_status_choices=_listing_status_choices(),
                           map_style_url=map_style, map_points=points, deals=deals, areas=areas,
                           area_counts=area_counts, selected_area=selected, distances=distances,
                           changes=changes, import_max_kib=MAX_UPLOAD_BYTES // 1024,
                           import_max_rows=MAX_IMPORT_ROWS, filters=filters, hunt=HUNT_QUERY,
                           **extra)


@bp.post("/")
@requires_role("member")
def create():
    try:
        data = _parse_property()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("realestate.home"))
    obj = Property(**data, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    queue_change_alerts("page")
    flash_ok(f"Added {obj.name}.")
    return htmx_redirect(url_for("realestate.home"))


@bp.get("/<int:item_id>")
@requires_role("viewer")
def detail(item_id):
    """One property: fields, deal calculator, map pin, notes."""
    from platform_app.apps.realestate.detail import property_detail
    obj = Property.get_scoped_or_404(item_id, f"Property {item_id} not found")
    d = property_detail(obj)
    from platform_app.apps.realestate.detail import property_history
    h = property_history(obj)
    map_style = current_app.config.get("MAP_STYLE_URL")
    points = [d["map_point"]] if d["map_point"] else []
    from platform_app.apps.realestate.desk import activities_for, facts_for, get_desk
    from platform_app.apps.realestate.dossier import dossier_for
    from platform_app.apps.realestate.models.activity import ACTIVITY_KINDS
    from platform_app.apps.realestate.pipeline import DRIVE_METHOD_LABELS, FACT_KIND_LABELS, status_label
    return render_template("realestate/detail.html", d=d, h=h, map_style_url=map_style,
                           map_points=points, desk=get_desk(obj),
                           dossier_intel=dossier_for(obj, facts_for(obj)),
                           activities=activities_for(obj), can_write=require_write(),
                           status_label=status_label, activity_kinds=ACTIVITY_KINDS,
                           drive_methods=list(DRIVE_METHOD_LABELS.items()),
                           fact_kinds=list(FACT_KIND_LABELS.items()))


@bp.get("/<int:item_id>/edit")
@requires_role("member")
def edit_form(item_id):
    obj = Property.get_scoped_or_404(item_id, f"Property {item_id} not found")
    return render_template("realestate/edit.html", item=obj, status_choices=_status_choices(),
                           kind_choices=_kind_choices(), listing_status_choices=_listing_status_choices())


@bp.post("/<int:item_id>/edit")
@requires_role("member")
def edit(item_id):
    obj = Property.get_scoped_or_404(item_id, f"Property {item_id} not found")
    try:
        data = _parse_property()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("realestate.edit_form", item_id=item_id))
    for k, v in data.items():
        setattr(obj, k, v)
    db.session.commit()
    queue_change_alerts("page")
    flash_ok(f"Updated {obj.name}.")
    return htmx_redirect(url_for("realestate.home"))


@bp.post("/<int:item_id>/delete")
@requires_role("member")
def delete(item_id):
    obj = Property.get_scoped_or_404(item_id, f"Property {item_id} not found")
    name = obj.name
    db.session.delete(obj)
    db.session.commit()
    flash_ok(f"Deleted {name}.")
    if request.headers.get("HX-Request", "").lower() == "true":
        return "", 200
    return redirect(url_for("realestate.home"))


@bp.post("/listings/import")
@requires_role("member")
def import_listings():
    """Upload a listings CSV: name, price, acres, drive time, notes, status."""
    from platform_app.apps.realestate.import_listings import (
        ImportLimitError, decode_upload, import_listings_csv,
    )
    f = request.files.get("file")
    if f is None or not f.filename:
        flash_error("Choose a CSV file to import")
        return redirect(url_for("realestate.home"))
    try:
        result = import_listings_csv(decode_upload(f.read()))
    except ImportLimitError as exc:
        flash_error(str(exc))
        return redirect(url_for("realestate.home")), 400
    except UnicodeDecodeError:
        flash_error("CSV must be UTF-8")
        return redirect(url_for("realestate.home"))
    queue_change_alerts("import")
    parts = []
    if result["added"]:
        parts.append(f"{result['added']} added")
    if result["updated"]:
        parts.append(f"{result['updated']} updated")
    if parts:
        flash_ok("Listings import: " + ", ".join(parts) + ".")
    if result["errors"]:
        flash_error("; ".join(result["errors"][:5]))
    return redirect(url_for("realestate.home"))


@bp.get("/export")
@requires_role("viewer")
def export_csv():
    """Download the property shortlist of the current workspace as CSV (any member role)."""
    return csv_export.csv_response()


# --- C7: tracker sheet import ---------------------------------------------------------------

@bp.post("/import")
@requires_role("member")
def import_sheet():
    """Upload a CSV export of the master tracker sheet (see import_sheet.py). Oversized files
    get HTTP 400. Price drops, status changes and new watch-area matches queue inbox alerts."""
    from platform_app.apps.realestate.import_sheet import ImportLimitError, decode_upload, import_sheet_csv
    f = request.files.get("file")
    if f is None or not f.filename:
        flash_error("Choose a CSV file to import")
        return redirect(url_for("realestate.home"))
    try:
        result = import_sheet_csv(decode_upload(f.read()))
    except ImportLimitError as exc:
        flash_error(str(exc))
        return redirect(url_for("realestate.home")), 400
    except UnicodeDecodeError:
        flash_error("CSV must be UTF-8")
        return redirect(url_for("realestate.home"))
    queue_change_alerts("import")
    flash_ok(f"Sheet import: {result['created']} new, {result['updated']} updated, "
             f"{result['unchanged']} unchanged, {result['alerts']} alerts.")
    if result["errors"]:
        flash_error(f"{len(result['errors'])} rows skipped: " + "; ".join(result["errors"][:5]))
    return htmx_redirect(url_for("realestate.home"))


# --- C7: watch areas ------------------------------------------------------------------------

def _parse_area():
    vals = check_area(optional_float("center_lat"), optional_float("center_lon"),
                      optional_float("radius_miles"), optional_float("max_price"),
                      optional_float("min_acreage"), optional_float("max_price_per_acre"))
    return dict(name=form_str("name", required=True), notes=form_str("notes", max_len=5000),
                enabled=bool_field("enabled", default=False), **vals)


@bp.post("/areas")
@requires_role("member")
def create_area():
    try:
        data = _parse_area()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("realestate.home") + "#watch-areas")
    area = WatchArea(workspace_id=current_workspace_id(), **data)
    db.session.add(area)
    db.session.commit()
    flash_ok(f"Added watch area {area.name}. New matches from now on alert the inbox.")
    return htmx_redirect(url_for("realestate.home") + "#watch-areas")


@bp.get("/areas/<int:area_id>/edit")
@requires_role("member")
def edit_area_form(area_id):
    area = WatchArea.get_scoped_or_404(area_id, f"Watch area {area_id} not found")
    return render_template("realestate/edit_area.html", area=area)


@bp.post("/areas/<int:area_id>/edit")
@requires_role("member")
def edit_area(area_id):
    area = WatchArea.get_scoped_or_404(area_id, f"Watch area {area_id} not found")
    try:
        data = _parse_area()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("realestate.edit_area_form", area_id=area_id))
    for k, v in data.items():
        setattr(area, k, v)
    db.session.commit()
    flash_ok(f"Updated watch area {area.name}.")
    return htmx_redirect(url_for("realestate.home") + "#watch-areas")


@bp.post("/areas/<int:area_id>/delete")
@requires_role("member")
def delete_area(area_id):
    area = WatchArea.get_scoped_or_404(area_id, f"Watch area {area_id} not found")
    name = area.name
    db.session.delete(area)
    db.session.commit()
    flash_ok(f"Deleted watch area {name}.")
    if request.headers.get("HX-Request", "").lower() == "true":
        return "", 200
    return redirect(url_for("realestate.home") + "#watch-areas")


from platform_app.apps.realestate.workbench_views import register as _register_workbench  # noqa: E402

_register_workbench(bp)
