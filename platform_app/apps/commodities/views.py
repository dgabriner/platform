"""Commodities Tracker pages: list, create, edit, delete with HTMX; price summaries and alerts."""
from flask import Blueprint, redirect, render_template, request, url_for

from platform_app.apps.commodities.basket_panel import basket_panel
from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.apps.commodities.models.recipe_line import RECIPE_NAME, RecipeLine, check_weight
from platform_app.apps.commodities.pricing import watched_summaries
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import (
    bool_field, flash_error, flash_ok, form_str, htmx_redirect, optional_float, optional_int,
    require_write,
)
from platform_app.core.workspaces import current_workspace_id
from platform_app.apps.commodities import export as csv_export

bp = Blueprint("commodities", __name__, url_prefix="/commodities")


def _series_choices():
    from platform_app.core.models import Series
    rows = db.session.execute(db.select(Series).order_by(Series.source, Series.external_id).limit(200)).scalars()
    return [("", "not linked")] + [(str(s.id), f"{s.key} - {s.title}"[:80]) for s in rows]


def _parse_commodity_form():
    name = form_str("name", required=True)
    category = form_str("category", required=True)
    unit = form_str("unit", required=True)
    series_source = form_str("series_source")
    series_key = form_str("series_key")
    series_id = optional_int("series_id")
    watching = bool_field("watching")
    alert_above = optional_float("alert_above")
    alert_below = optional_float("alert_below")
    notes = form_str("notes", max_len=5000)
    return dict(name=name, category=category, unit=unit, series_source=series_source,
                series_key=series_key, series_id=series_id, watching=watching,
                alert_above=alert_above, alert_below=alert_below, notes=notes)


@bp.get("/")
@requires_role("viewer")
def home():
    rows = db.session.execute(Commodity.scoped().order_by(Commodity.watching.desc(), Commodity.name)
                              .limit(200)).scalars().all()
    chart_row = next((r for r in rows if r.series_id), None)
    summaries = watched_summaries(rows)
    from platform_app.apps.commodities.intel import dashboard_payload, rebased_chart
    from platform_app.core.ui.chartjson import chart_json
    list_id = request.args.get("list", type=int)
    desk = dashboard_payload(rows, list_id=list_id)
    chart_rows = [r["commodity"] for r in desk["rows"][:6]]
    return render_template("commodities/home.html", commodities=rows,
                           watching=sum(1 for r in rows if r.watching),
                           can_write=require_write(), series_choices=_series_choices(),
                           chart_row=chart_row, summaries=summaries, desk=desk,
                           compare_json=chart_json(rebased_chart(chart_rows)))




@bp.get("/basket")
@requires_role("viewer")
def basket():
    """Bakery-input basket: category filter of the watchlist (not a cost-share index)."""
    from platform_app.apps.commodities import BAKERY_BASKET_CATEGORIES
    rows = db.session.execute(
        Commodity.scoped().where(Commodity.category.in_(sorted(BAKERY_BASKET_CATEGORIES)))
        .order_by(Commodity.category, Commodity.name).limit(200)).scalars().all()
    # Also include explicit bakery category rows
    extra = db.session.execute(
        Commodity.scoped().where(Commodity.category == "bakery")
        .order_by(Commodity.name).limit(50)).scalars().all()
    seen = {r.id for r in rows}
    for r in extra:
        if r.id not in seen:
            rows.append(r)
    summaries = watched_summaries(rows)
    by_cat = {}
    for r in rows:
        by_cat.setdefault(r.category, []).append(r)
    return render_template(
        "commodities/basket.html", commodities=rows, by_category=by_cat,
        summaries=summaries, watching=sum(1 for r in rows if r.watching),
        can_write=require_write(), panel=basket_panel(rows))


@bp.post("/basket/weights")
@requires_role("member")
def update_recipe_weights():
    """Update SourFlour line weights, and optionally add one ingredient (cap 40)."""
    lines = db.session.execute(RecipeLine.scoped().order_by(RecipeLine.id)).scalars().all()
    try:
        for line in lines:
            raw = (request.form.get(f"weight_{line.id}") or "").strip()
            if raw:
                line.weight = check_weight(raw)
        ingredient = form_str("ingredient_name", max_len=80)
        if ingredient:
            if len(lines) >= 40:
                raise ValueError("A recipe can have at most 40 lines")
            commodity_id = optional_int("commodity_id")
            if commodity_id is not None:
                owned = db.session.execute(
                    Commodity.scoped().where(Commodity.id == commodity_id)).scalar()
                if owned is None:
                    raise ValueError("That commodity is not in this workspace")
            db.session.add(RecipeLine(
                workspace_id=current_workspace_id(), recipe_name=RECIPE_NAME,
                ingredient_name=ingredient, commodity_id=commodity_id,
                weight=check_weight(optional_float("weight")),
                notes=form_str("notes", max_len=500)))
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("commodities.basket"))
    db.session.commit()
    flash_ok(f"Updated {RECIPE_NAME} weights.")
    return htmx_redirect(url_for("commodities.basket"))


@bp.post("/basket/lines/<int:line_id>/delete")
@requires_role("member")
def delete_recipe_line(line_id):
    line = RecipeLine.get_scoped_or_404(line_id, f"Recipe line {line_id} not found")
    db.session.delete(line)
    db.session.commit()
    flash_ok(f"Removed {line.ingredient_name}.")
    return htmx_redirect(url_for("commodities.basket"))


@bp.get("/weekly")
@requires_role("viewer")
def weekly():
    """Deterministic weekly movers summary (AI narrative deferred; seam in weekly.py)."""
    from platform_app.apps.commodities.weekly import summarize_weekly
    payload = summarize_weekly(current_workspace_id())
    return render_template("commodities/weekly.html", summary=payload, can_write=require_write())

@bp.get("/<int:item_id>")
@requires_role("viewer")
def detail(item_id):
    """One commodity: latest price, 5 year range, chart, recent observations, rules, watchlists."""
    from platform_app.apps.commodities.detail import commodity_detail
    obj = Commodity.get_scoped_or_404(item_id, f"Commodity {item_id} not found")
    return render_template("commodities/detail.html", d=commodity_detail(obj))


@bp.post("/")
@requires_role("member")
def create():
    try:
        data = _parse_commodity_form()
    except ValueError as exc:
        flash_error(str(exc))
        return redirect(url_for("commodities.home"))
    obj = Commodity(**data, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok(f"Added {obj.name}.")
    return htmx_redirect(url_for("commodities.home"))


@bp.get("/<int:item_id>/edit")
@requires_role("member")
def edit_form(item_id):
    obj = Commodity.get_scoped_or_404(item_id, f"Commodity {item_id} not found")
    return render_template("commodities/edit.html", item=obj, series_choices=_series_choices())


@bp.post("/<int:item_id>/edit")
@requires_role("member")
def edit(item_id):
    obj = Commodity.get_scoped_or_404(item_id, f"Commodity {item_id} not found")
    try:
        data = _parse_commodity_form()
    except ValueError as exc:
        flash_error(str(exc))
        return redirect(url_for("commodities.edit_form", item_id=item_id))
    for k, v in data.items():
        setattr(obj, k, v)
    db.session.commit()
    flash_ok(f"Updated {obj.name}.")
    return htmx_redirect(url_for("commodities.home"))


@bp.post("/<int:item_id>/delete")
@requires_role("member")
def delete(item_id):
    obj = Commodity.get_scoped_or_404(item_id, f"Commodity {item_id} not found")
    name = obj.name
    db.session.delete(obj)
    db.session.commit()
    flash_ok(f"Deleted {name}.")
    if request.headers.get("HX-Request", "").lower() == "true":
        return "", 200  # empty swap removes the row
    return redirect(url_for("commodities.home"))


@bp.get("/export")
@requires_role("viewer")
def export_csv():
    """Download the commodity watchlist of the current workspace as CSV (any member role)."""
    return csv_export.csv_response()
