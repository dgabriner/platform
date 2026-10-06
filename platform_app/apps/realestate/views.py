"""Real Estate Watch pages: property CRUD with HTMX; deal calculator vs shortlist median."""
from flask import Blueprint, current_app, redirect, render_template, request, url_for

from platform_app.apps.realestate import STATUSES
from platform_app.apps.realestate.deals import shortlist_deals
from platform_app.apps.realestate.models.property import Property
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import (
    flash_error, flash_ok, form_str, htmx_redirect, optional_float, optional_int, require_write,
)
from platform_app.core.workspaces import current_workspace_id
from platform_app.apps.realestate import export as csv_export

bp = Blueprint("realestate", __name__, url_prefix="/realestate")


def _status_choices():
    return [(s, s) for s in STATUSES]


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
    return dict(name=name, status=status, address=address, county=county, state=state,
                price=price, acreage=acreage, latitude=latitude, longitude=longitude,
                listing_url=listing_url, down_payment_pct=down_payment_pct,
                loan_rate_pct=loan_rate_pct, loan_term_years=loan_term_years, notes=notes)


@bp.get("/")
@requires_role("viewer")
def home():
    rows = db.session.execute(Property.scoped().order_by(Property.id.desc()).limit(500)).scalars().all()
    order = {s: i for i, s in enumerate(STATUSES)}
    rows_sorted = sorted(rows, key=lambda p: order.get(p.status, len(order)))
    counts = {s: sum(1 for p in rows if p.status == s) for s in STATUSES}
    map_style = current_app.config.get("MAP_STYLE_URL")
    points = [{"name": p.name, "lat": p.latitude, "lon": p.longitude}
              for p in rows if p.latitude is not None and p.longitude is not None]
    deals = shortlist_deals(rows)
    return render_template("realestate/home.html", properties=rows_sorted, counts=counts,
                           can_write=require_write(), status_choices=_status_choices(),
                           map_style_url=map_style, map_points=points, deals=deals)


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
    flash_ok(f"Added {obj.name}.")
    return htmx_redirect(url_for("realestate.home"))


@bp.get("/<int:item_id>")
@requires_role("viewer")
def detail(item_id):
    """One property: fields, deal calculator, map pin, notes."""
    from platform_app.apps.realestate.detail import property_detail
    obj = Property.get_scoped_or_404(item_id, f"Property {item_id} not found")
    d = property_detail(obj)
    map_style = current_app.config.get("MAP_STYLE_URL")
    points = [d["map_point"]] if d["map_point"] else []
    return render_template("realestate/detail.html", d=d, map_style_url=map_style,
                           map_points=points)


@bp.get("/<int:item_id>/edit")
@requires_role("member")
def edit_form(item_id):
    obj = Property.get_scoped_or_404(item_id, f"Property {item_id} not found")
    return render_template("realestate/edit.html", item=obj, status_choices=_status_choices())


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


@bp.get("/export")
@requires_role("viewer")
def export_csv():
    """Download the property shortlist of the current workspace as CSV (any member role)."""
    return csv_export.csv_response()
