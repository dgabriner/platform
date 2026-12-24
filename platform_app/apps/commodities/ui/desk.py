"""Supplier book, quote entry, watchlists, and the procurement workbench."""
from datetime import date

from flask import Blueprint, render_template, request, url_for
from sqlalchemy.exc import IntegrityError

from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.apps.commodities.models.consumption import Consumption
from platform_app.apps.commodities.models.mill_profile import MillProfile
from platform_app.apps.commodities.models.supplier import Supplier, SupplierQuote
from platform_app.apps.commodities.models.watch_list import WatchList, WatchListItem
from platform_app.apps.commodities.procurement import mill_versus_flour, workbench
from platform_app.apps.commodities.quotes import compare_quote
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import (
    flash_error, flash_ok, form_str, htmx_redirect, optional_float, optional_int, parse_date,
    require_write,
)
from platform_app.core.workspaces import current_workspace_id

bp = Blueprint("commodities_desk", __name__, url_prefix="/commodities")


def _commodities():
    return db.session.execute(Commodity.scoped().order_by(Commodity.name).limit(200)).scalars().all()


@bp.get("/suppliers")
@requires_role("viewer")
def suppliers():
    rows = db.session.execute(Supplier.scoped().order_by(Supplier.name).limit(200)).scalars().all()
    quotes = db.session.execute(
        SupplierQuote.scoped().order_by(SupplierQuote.quoted_on.desc(), SupplierQuote.id.desc()).limit(200)
    ).scalars().all()
    comparisons = [compare_quote(q) for q in quotes]
    return render_template(
        "commodities/suppliers.html", suppliers=rows, quotes=quotes, comparisons=comparisons,
        commodities=_commodities(), can_write=require_write(), today=date.today().isoformat())


@bp.post("/suppliers")
@requires_role("member")
def create_supplier():
    try:
        name = form_str("name", required=True)
        db.session.add(Supplier(
            workspace_id=current_workspace_id(), name=name,
            contact=form_str("contact"), lead_time_days=optional_int("lead_time_days"),
            min_order_note=form_str("min_order_note"), notes=form_str("notes", max_len=2000)))
        db.session.commit()
        flash_ok(f"Added supplier {name}.")
    except (ValueError, TypeError, IntegrityError) as exc:
        db.session.rollback()
        flash_error(
            "That supplier name is already in this workspace."
            if isinstance(exc, IntegrityError) else str(exc)
        )
    return htmx_redirect(url_for("commodities_desk.suppliers"))


@bp.post("/quotes")
@requires_role("member")
def create_quote():
    try:
        supplier_id = optional_int("supplier_id")
        supplier = Supplier.get_scoped_or_404(supplier_id, "Supplier not found") if supplier_id else None
        if supplier is None:
            raise ValueError("supplier is required")
        commodity_id = optional_int("commodity_id")
        if commodity_id is not None:
            Commodity.get_scoped_or_404(commodity_id, "Commodity not found")
        quoted_on = parse_date("quoted_on", required=True)
        package_qty = optional_float("package_qty")
        package_price = optional_float("package_price")
        if package_qty is None or package_price is None:
            raise ValueError("package_qty and package_price are required")
        db.session.add(SupplierQuote(
            workspace_id=current_workspace_id(), supplier_id=supplier.id, commodity_id=commodity_id,
            quoted_on=quoted_on, package_qty=package_qty,
            package_unit=form_str("package_unit", required=True, max_len=40),
            package_price=package_price,
            freight=optional_float("freight") or 0.0,
            currency=(form_str("currency", max_len=8) or "USD"),
            notes=form_str("notes", max_len=2000)))
        db.session.commit()
        flash_ok("Saved quote.")
    except (ValueError, TypeError) as exc:
        db.session.rollback()
        flash_error(str(exc))
    return htmx_redirect(url_for("commodities_desk.suppliers"))


@bp.post("/watchlists")
@requires_role("member")
def create_watchlist():
    try:
        name = form_str("list_name", required=True, max_len=80)
        row = WatchList(workspace_id=current_workspace_id(), name=name, notes=form_str("notes", max_len=500))
        db.session.add(row)
        db.session.flush()
        for raw in request.form.getlist("commodity_id"):
            commodity_id = int(raw)
            Commodity.get_scoped_or_404(commodity_id, "Commodity not found")
            db.session.add(WatchListItem(
                workspace_id=current_workspace_id(), watch_list_id=row.id, commodity_id=commodity_id))
        db.session.commit()
        flash_ok(f"Saved watchlist {name}.")
    except (ValueError, TypeError, IntegrityError) as exc:
        db.session.rollback()
        flash_error(
            "That watchlist name is already in this workspace."
            if isinstance(exc, IntegrityError) else str(exc)
        )
    return htmx_redirect(url_for("commodities.home"))


@bp.get("/procurement")
@requires_role("viewer")
def procurement():
    return render_template(
        "commodities/procurement.html", board=workbench(), commodities=_commodities(),
        can_write=require_write())


@bp.post("/procurement/consumption")
@requires_role("member")
def save_consumption():
    try:
        commodity_id = optional_int("commodity_id")
        if commodity_id is None:
            raise ValueError("commodity is required")
        Commodity.get_scoped_or_404(commodity_id, "Commodity not found")
        monthly_qty = optional_float("monthly_qty")
        if monthly_qty is None:
            raise ValueError("monthly_qty is required")
        row = db.session.execute(
            Consumption.scoped().where(Consumption.commodity_id == commodity_id)).scalar()
        if row is None:
            row = Consumption(workspace_id=current_workspace_id(), commodity_id=commodity_id,
                              monthly_qty=monthly_qty,
                              unit=form_str("unit", required=True, max_len=40),
                              inventory_qty=optional_float("inventory_qty") or 0.0)
            db.session.add(row)
        else:
            row.monthly_qty = monthly_qty
            row.unit = form_str("unit", required=True, max_len=40)
            row.inventory_qty = optional_float("inventory_qty") or 0.0
        row.purchase_every_days = optional_int("purchase_every_days")
        db.session.commit()
        flash_ok("Saved monthly use.")
    except (ValueError, TypeError) as exc:
        db.session.rollback()
        flash_error(str(exc))
    return htmx_redirect(url_for("commodities_desk.procurement"))


@bp.post("/procurement/mill")
@requires_role("member")
def save_mill():
    try:
        profile = db.session.execute(MillProfile.scoped()).scalar()
        if profile is None:
            profile = MillProfile(workspace_id=current_workspace_id())
            db.session.add(profile)
        for field in (
            "flour_lb_month", "extraction_rate", "throughput_lb_hour", "equipment_cost",
            "equipment_life_lb", "kwh_per_flour_lb", "labor_hours_per_flour_lb", "labor_rate",
            "maintenance_per_flour_lb", "transport_per_wheat_lb", "wheat_price_per_lb",
            "flour_price_per_lb", "electricity_price_per_kwh",
        ):
            value = optional_float(field)
            if value is not None:
                setattr(profile, field, value)
        db.session.commit()
        flash_ok("Saved mill assumptions.")
    except (ValueError, TypeError) as exc:
        db.session.rollback()
        flash_error(str(exc))
    return htmx_redirect(url_for("commodities_desk.procurement"))


@bp.get("/procurement/mill-preview")
@requires_role("viewer")
def mill_preview():
    profile = db.session.execute(MillProfile.scoped()).scalar()
    result = mill_versus_flour(profile) if profile is not None else None
    return render_template("commodities/_mill.html", mill=result, profile=profile)
