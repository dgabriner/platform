"""Macro Portfolio Planner pages: holdings CRUD with HTMX; allocation pie and rebalance."""
import json

from flask import Blueprint, redirect, render_template, request, url_for

from platform_app.apps.portfolio.allocation import holding_allocation
from platform_app.apps.portfolio.models.holding import Holding, check_target_weight
from platform_app.apps.portfolio.models.scenario import Scenario
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import (
    flash_error, flash_ok, form_str, htmx_redirect, optional_float, optional_int, require_write,
)
from platform_app.core.workspaces import current_workspace_id
from platform_app.apps.portfolio import export as csv_export

bp = Blueprint("portfolio", __name__, url_prefix="/portfolio")


def _series_choices():
    from platform_app.core.models import Series
    rows = db.session.execute(db.select(Series).order_by(Series.source, Series.external_id).limit(200)).scalars()
    return [("", "not linked")] + [(str(s.id), f"{s.key} - {s.title}"[:80]) for s in rows]


def _parse_holding():
    symbol = form_str("symbol", required=True, max_len=40)
    name = form_str("name")
    account = form_str("account")
    qty = optional_float("quantity")
    if qty is None:
        raise ValueError("quantity is required")
    cost_basis = optional_float("cost_basis")
    series_id = optional_int("series_id")
    target_weight = check_target_weight(optional_float("target_weight"))
    notes = form_str("notes", max_len=5000)
    return dict(symbol=symbol, name=name, account=account, quantity=qty,
                cost_basis=cost_basis, series_id=series_id, target_weight=target_weight, notes=notes)


@bp.get("/")
@requires_role("viewer")
def home():
    holdings = db.session.execute(Holding.scoped().order_by(Holding.account, Holding.symbol)
                                  .limit(500)).scalars().all()
    scenarios = db.session.execute(Scenario.scoped().order_by(Scenario.id).limit(100)).scalars().all()
    total_cost = sum(h.quantity * h.cost_basis for h in holdings if h.cost_basis is not None)
    chart_row = next((h for h in holdings if h.series_id), None)
    allocation = holding_allocation(holdings)
    return render_template("portfolio/home.html", holdings=holdings, scenarios=scenarios,
                           total_cost=total_cost, can_write=require_write(),
                           series_choices=_series_choices(), chart_row=chart_row,
                           allocation=allocation, pie_json=json.dumps(allocation["pie"]))


@bp.post("/holdings")
@requires_role("member")
def create_holding():
    try:
        data = _parse_holding()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("portfolio.home"))
    obj = Holding(**data, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok(f"Added holding {obj.symbol}.")
    return htmx_redirect(url_for("portfolio.home"))


@bp.get("/holdings/<int:item_id>")
@requires_role("viewer")
def detail(item_id):
    """One holding: fields, allocation share, linked series chart, workspace scenarios."""
    from platform_app.apps.portfolio.detail import holding_detail
    obj = Holding.get_scoped_or_404(item_id, f"Holding {item_id} not found")
    return render_template("portfolio/detail.html", d=holding_detail(obj))


@bp.get("/holdings/<int:item_id>/edit")
@requires_role("member")
def edit_holding_form(item_id):
    obj = Holding.get_scoped_or_404(item_id, f"Holding {item_id} not found")
    return render_template("portfolio/edit_holding.html", item=obj, series_choices=_series_choices())


@bp.post("/holdings/<int:item_id>/edit")
@requires_role("member")
def edit_holding(item_id):
    obj = Holding.get_scoped_or_404(item_id, f"Holding {item_id} not found")
    try:
        data = _parse_holding()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("portfolio.edit_holding_form", item_id=item_id))
    for k, v in data.items():
        setattr(obj, k, v)
    db.session.commit()
    flash_ok(f"Updated {obj.symbol}.")
    return htmx_redirect(url_for("portfolio.home"))


@bp.post("/holdings/<int:item_id>/delete")
@requires_role("member")
def delete_holding(item_id):
    obj = Holding.get_scoped_or_404(item_id, f"Holding {item_id} not found")
    sym = obj.symbol
    db.session.delete(obj)
    db.session.commit()
    flash_ok(f"Deleted {sym}.")
    if request.headers.get("HX-Request", "").lower() == "true":
        return "", 200
    return redirect(url_for("portfolio.home"))


@bp.get("/holdings/export")
@requires_role("viewer")
def export_csv():
    """Download the holdings of the current workspace as CSV (any member role)."""
    return csv_export.csv_response()
