"""Macro Portfolio Planner pages: holdings CRUD with HTMX; allocation pie and rebalance;
transactions with CSV import (C5)."""
import json
from datetime import date

from flask import Blueprint, redirect, render_template, request, url_for

from platform_app.apps.portfolio.allocation import convert_allocation_usd, holding_allocation
from platform_app.apps.portfolio.fx import load_fx_book
from platform_app.apps.portfolio.models.holding import (
    ASSET_CLASSES, Holding, check_asset_class, check_label, check_target_weight,
)
from platform_app.apps.portfolio.models.scenario import Scenario
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import (
    flash_error, flash_ok, form_str, htmx_redirect, optional_float, optional_int, parse_date, require_write,
)
from platform_app.core.workspaces import current_workspace_id
from platform_app.apps.portfolio import export as csv_export
from platform_app.apps.portfolio.import_csv import (
    MAX_IMPORT_ROWS,
    MAX_UPLOAD_BYTES,
    ImportLimitError,
    decode_csv_upload,
    import_holdings_csv,
)
from platform_app.apps.portfolio.scenario_stress import stress_allocation
from platform_app.apps.portfolio.import_transactions import import_transactions_csv
from platform_app.apps.portfolio.models.transaction import KINDS, Transaction, check_transaction
from platform_app.apps.portfolio.returns import workspace_returns
from platform_app.apps.portfolio.ledger import delete_error, normalize_symbol, sell_error
from platform_app.apps.portfolio.dashboard import macro_tiles
from platform_app.apps.portfolio.quota import tiingo_quota
from platform_app.apps.portfolio.panels import SNAPSHOT_COLUMNS, assemble, snapshot_rows
from platform_app.apps.portfolio.models.shock import ScenarioShock, check_shock
from platform_app.core.export import csv_response

bp = Blueprint("portfolio", __name__, url_prefix="/portfolio")


def _series_choices():
    from platform_app.core.models import Series
    rows = db.session.execute(db.select(Series).order_by(Series.source, Series.external_id).limit(200)).scalars()
    return [("", "not linked")] + [(str(s.id), f"{s.key} - {s.title}"[:80]) for s in rows]


def _asset_choices():
    return [("", "not set")] + [(name, name) for name in ASSET_CLASSES]


def _parse_holding():
    symbol = normalize_symbol(form_str("symbol", required=True, max_len=40))
    name = form_str("name")
    account = form_str("account")
    qty = optional_float("quantity")
    if qty is None:
        raise ValueError("quantity is required")
    cost_basis = optional_float("cost_basis")
    series_id = optional_int("series_id")
    target_weight = check_target_weight(optional_float("target_weight"))
    asset_class = check_asset_class(form_str("asset_class", max_len=80))
    thesis_label = check_label(form_str("thesis_label", max_len=80), "thesis label")
    notes = form_str("notes", max_len=5000)
    return dict(symbol=symbol, name=name, account=account, quantity=qty,
                cost_basis=cost_basis, series_id=series_id, target_weight=target_weight,
                asset_class=asset_class, thesis_label=thesis_label, notes=notes)


@bp.get("/")
@requires_role("viewer")
def home():
    holdings = db.session.execute(Holding.scoped().order_by(Holding.account, Holding.symbol)
                                  .limit(500)).scalars().all()
    scenarios = db.session.execute(Scenario.scoped().order_by(Scenario.id).limit(100)).scalars().all()
    fx = load_fx_book(current_workspace_id())
    total_cost = 0.0
    for holding in holdings:
        if holding.cost_basis is None:
            continue
        local = holding.quantity * holding.cost_basis
        usd, _source = fx.to_usd(local, holding.currency or "USD", date.today())
        total_cost += local if usd is None else usd
    chart_row = next((h for h in holdings if h.series_id), None)
    allocation = convert_allocation_usd(
        holding_allocation(holdings), load_fx_book(current_workspace_id()), date.today())
    transactions = db.session.execute(
        Transaction.scoped().order_by(Transaction.date.desc(), Transaction.id.desc()).limit(200)).scalars().all()
    return render_template("portfolio/home.html", holdings=holdings, scenarios=scenarios,
                           transactions=transactions, transaction_kinds=KINDS,
                           returns=workspace_returns(current_workspace_id()),
                           macro_tiles=macro_tiles(), quota=tiingo_quota(current_workspace_id()),
                           total_cost=total_cost, can_write=require_write(),
                           series_choices=_series_choices(), asset_choices=_asset_choices(),
                           chart_row=chart_row,
                           allocation=allocation, pie_json=json.dumps(allocation["pie"]),
                           pro=assemble(holdings, allocation),
                           import_max_kib=MAX_UPLOAD_BYTES // 1024,
                           import_max_rows=MAX_IMPORT_ROWS)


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
    return render_template("portfolio/edit_holding.html", item=obj, series_choices=_series_choices(),
                           asset_choices=_asset_choices())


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


@bp.get("/snapshot/export")
@requires_role("viewer")
def export_snapshot():
    """CSV of this workspace's performance snapshot (value, cost, gains, income)."""
    holdings = db.session.execute(
        Holding.scoped().order_by(Holding.symbol).limit(500)).scalars().all()
    return csv_response(SNAPSHOT_COLUMNS, snapshot_rows(holdings), app="portfolio", table="snapshot")


@bp.post("/holdings/import")
@requires_role("member")
def import_holdings():
    """Upload a UTF-8 CSV of holdings (symbol, quantity required; matches export columns).

    Caps: MAX_UPLOAD_BYTES and MAX_IMPORT_ROWS. Re-import upserts by symbol in the workspace.
    Oversized or too-many-row uploads get a flash and HTTP 400.
    """
    f = request.files.get("file")
    if f is None or not f.filename:
        flash_error("Choose a CSV file to import")
        return redirect(url_for("portfolio.home"))
    raw = f.read()
    try:
        text = decode_csv_upload(raw)
    except ImportLimitError as exc:
        flash_error(str(exc))
        return redirect(url_for("portfolio.home")), 400
    except UnicodeDecodeError:
        flash_error("CSV must be UTF-8")
        return redirect(url_for("portfolio.home"))
    try:
        result = import_holdings_csv(text, commit=True)
    except ImportLimitError as exc:
        flash_error(str(exc))
        return redirect(url_for("portfolio.home")), 400
    parts = []
    if result["added"]:
        parts.append(f"{result['added']} added")
    if result["updated"]:
        parts.append(f"{result['updated']} updated")
    if parts:
        flash_ok(f"Import complete: {', '.join(parts)}.")
    if result["errors"]:
        flash_error("; ".join(result["errors"][:5]))
    if not parts and not result["errors"]:
        flash_error("No holdings imported")
    return htmx_redirect(url_for("portfolio.home"))


@bp.get("/scenarios/<int:item_id>")
@requires_role("viewer")
def scenario_detail(item_id):
    """Scenario what-if on the current seeded allocation (offline heuristic)."""
    scenario = Scenario.get_scoped_or_404(item_id, f"Scenario {item_id} not found")
    holdings = db.session.execute(Holding.scoped().order_by(Holding.account, Holding.symbol)
                                  .limit(500)).scalars().all()
    stress = stress_allocation(holdings, scenario)
    return render_template("portfolio/scenario_detail.html", d=stress, can_write=require_write())


@bp.post("/scenarios/<int:item_id>/shocks")
@requires_role("member")
def create_shock(item_id):
    """Add one factor move. Oil +30 is a 30 percent price rise. Rates +1 is one yield point."""
    scenario = Scenario.get_scoped_or_404(item_id, f"Scenario {item_id} not found")
    try:
        factor, change, label = check_shock(
            form_str("factor"), optional_float("change_pct"), form_str("thesis_label", max_len=200))
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("portfolio.scenario_detail", item_id=item_id))
    db.session.add(ScenarioShock(
        workspace_id=current_workspace_id(), scenario_id=scenario.id, factor=factor,
        change_pct=change, thesis_label=label, notes=form_str("notes", max_len=5000)))
    db.session.commit()
    flash_ok(f"Added {factor} {change:+g}% shock.")
    return htmx_redirect(url_for("portfolio.scenario_detail", item_id=item_id))


@bp.post("/scenarios/<int:item_id>/shocks/<int:shock_id>/delete")
@requires_role("member")
def delete_shock(item_id, shock_id):
    scenario = Scenario.get_scoped_or_404(item_id, f"Scenario {item_id} not found")
    shock = ScenarioShock.get_scoped_or_404(shock_id, f"Shock {shock_id} not found")
    if shock.scenario_id != scenario.id:
        flash_error("That shock is not on this scenario.")
        return redirect(url_for("portfolio.scenario_detail", item_id=item_id))
    db.session.delete(shock)
    db.session.commit()
    flash_ok("Deleted shock.")
    return htmx_redirect(url_for("portfolio.scenario_detail", item_id=item_id))



def _upload_text():
    """(text, error response) for a CSV upload with the shared size cap."""
    f = request.files.get("file")
    if f is None or not f.filename:
        flash_error("Choose a CSV file to import")
        return None, redirect(url_for("portfolio.home"))
    try:
        return decode_csv_upload(f.read()), None
    except ImportLimitError as exc:
        flash_error(str(exc))
        return None, (redirect(url_for("portfolio.home")), 400)
    except UnicodeDecodeError:
        flash_error("CSV must be UTF-8")
        return None, redirect(url_for("portfolio.home"))


@bp.post("/transactions")
@requires_role("member")
def create_transaction():
    """Add one buy, sell, dividend or fee to a holding of this workspace."""
    try:
        holding_id = optional_int("holding_id")
        holding = db.session.execute(Holding.scoped().where(Holding.id == holding_id)).scalar() \
            if holding_id else None
        if holding is None:
            raise ValueError("choose a holding")
        d = parse_date("date", required=True)
        kind, qty, price, amount = check_transaction(
            form_str("kind"), optional_float("quantity"), optional_float("price"), optional_float("amount"))
        problem = sell_error(holding, d, kind, qty)
        if problem:
            raise ValueError(problem)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("portfolio.home") + "#transactions")
    db.session.add(Transaction(workspace_id=current_workspace_id(), holding_id=holding.id, date=d, kind=kind,
                               quantity=qty, price=price, amount=amount, notes=form_str("notes", max_len=5000)))
    db.session.commit()
    flash_ok(f"Added {kind} for {holding.symbol}.")
    return htmx_redirect(url_for("portfolio.home") + "#transactions")


@bp.post("/transactions/<int:item_id>/delete")
@requires_role("member")
def delete_transaction(item_id):
    obj = Transaction.get_scoped_or_404(item_id, f"Transaction {item_id} not found")
    problem = delete_error(obj)
    if problem:
        flash_error(problem)
        if request.headers.get("HX-Request", "").lower() == "true":
            return htmx_redirect(url_for("portfolio.home") + "#transactions")
        return redirect(url_for("portfolio.home") + "#transactions")
    db.session.delete(obj)
    db.session.commit()
    flash_ok("Deleted transaction.")
    if request.headers.get("HX-Request", "").lower() == "true":
        return "", 200
    return redirect(url_for("portfolio.home") + "#transactions")


@bp.post("/transactions/import")
@requires_role("member")
def import_transactions():
    """Upload a UTF-8 CSV of transactions (date, symbol, kind; quantity + price or amount).

    Same caps as the holdings import (HTTP 400 when exceeded). Re-import skips stored rows."""
    text, error = _upload_text()
    if error is not None:
        return error
    try:
        result = import_transactions_csv(text, commit=True)
    except ImportLimitError as exc:
        flash_error(str(exc))
        return redirect(url_for("portfolio.home")), 400
    parts = [f"{result['added']} added"]
    if result["holdings_created"]:
        n = result["holdings_created"]
        parts.append(f"{n} holding{'s' if n != 1 else ''} created")
    if result["skipped"]:
        parts.append(f"{result['skipped']} already stored")
    if result["rejected"]:
        parts.append(f"{result['rejected']} rejected")
    flash_ok(f"Transactions import: {', '.join(parts)}.")
    if result["errors"]:
        flash_error("; ".join(result["errors"][:5]))
    return htmx_redirect(url_for("portfolio.home") + "#transactions")
