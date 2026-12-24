"""Holdings, Research, and Risk Lab workflows. Analysis only; no trade execution."""
from datetime import date

from flask import Blueprint, redirect, render_template, request, url_for

from platform_app.apps.portfolio.performance import portfolio_points

from platform_app.apps.portfolio.adapters import preview_csv, rows_to_native_csv
from platform_app.apps.portfolio.allocation import convert_allocation_usd, holding_allocation
from platform_app.apps.portfolio.books import ensure_default_book
from platform_app.apps.portfolio.cash import cash_by_account
from platform_app.apps.portfolio.fx import load_fx_book
from platform_app.apps.portfolio.import_csv import ImportLimitError, decode_csv_upload
from platform_app.apps.portfolio.import_transactions import import_transactions_csv
from platform_app.apps.portfolio.leverage import leverage_snapshot
from platform_app.apps.portfolio.models.book import (
    CASH_KINDS, JOURNAL_KINDS, Account, Benchmark, CashMovement, JournalEntry,
)
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.models.scenario import Scenario
from platform_app.apps.portfolio.models.transaction import Transaction
from platform_app.apps.portfolio.nav import book_nav
from platform_app.apps.portfolio.panels import assemble
from platform_app.apps.portfolio.reconcile import reconcile_book
from platform_app.apps.portfolio.replay import replay_window
from platform_app.apps.portfolio.research import research_tiles
from platform_app.apps.portfolio.returns import load_price_book, workspace_returns
from platform_app.apps.portfolio.risk import concentration, metrics_from_nav
from platform_app.apps.portfolio.scenario_stress import stress_allocation
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import (
    flash_error, flash_ok, form_str, htmx_redirect, optional_float, parse_date, require_write,
)
from platform_app.core.workspaces import current_workspace_id

bp = Blueprint("portfolio_terminal", __name__, url_prefix="/portfolio")


def _holdings():
    return db.session.execute(
        Holding.scoped().order_by(Holding.account, Holding.symbol).limit(500)).scalars().all()


def _txns():
    return db.session.execute(
        Transaction.scoped().order_by(Transaction.date, Transaction.id)).scalars().all()


@bp.get("/holdings")
@requires_role("viewer")
def holdings_workflow():
    book = ensure_default_book()
    db.session.commit()
    holdings = _holdings()
    txns = _txns()
    accounts = db.session.execute(Account.scoped().order_by(Account.name)).scalars().all()
    movements = db.session.execute(
        CashMovement.scoped().order_by(CashMovement.date.desc(), CashMovement.id.desc()).limit(200)
    ).scalars().all()
    recon = reconcile_book(holdings, txns)
    cash_map = cash_by_account(movements)
    fx = load_fx_book(current_workspace_id())
    nav = book_nav(holdings, load_price_book(holdings, txns, date.today()), fx, movements, date.today())
    return render_template(
        "portfolio/holdings.html", book=book, holdings=holdings, accounts=accounts,
        movements=movements, cash_kinds=CASH_KINDS,
        cash_kind_choices=[(k, k) for k in CASH_KINDS if k != "transfer_in"],
        recon=recon, cash_map=cash_map,
        nav=nav, can_write=require_write(), preview=None)


@bp.post("/holdings/cash")
@requires_role("member")
def add_cash():
    ensure_default_book()
    try:
        account_id = request.form.get("account_id", type=int)
        account = db.session.execute(Account.scoped().where(Account.id == account_id)).scalar()
        if account is None:
            raise ValueError("choose an account")
        d = parse_date("date", required=True)
        kind = (form_str("kind") or "").strip().lower()
        amount = optional_float("amount")
        other_id = request.form.get("counterparty_account_id", type=int)
        if kind == "transfer_out":
            other = db.session.execute(Account.scoped().where(Account.id == other_id)).scalar()
            if other is None or other.id == account.id:
                raise ValueError("choose a different destination account")
            db.session.add(CashMovement(
                workspace_id=current_workspace_id(), account_id=account.id, date=d,
                kind="transfer_out", amount=amount, currency=account.currency,
                counterparty_account_id=other.id, notes=form_str("notes", max_len=5000)))
            db.session.add(CashMovement(
                workspace_id=current_workspace_id(), account_id=other.id, date=d,
                kind="transfer_in", amount=amount, currency=other.currency,
                counterparty_account_id=account.id, notes=form_str("notes", max_len=5000)))
        else:
            db.session.add(CashMovement(
                workspace_id=current_workspace_id(), account_id=account.id, date=d,
                kind=kind, amount=amount, currency=account.currency,
                notes=form_str("notes", max_len=5000)))
        db.session.commit()
    except (ValueError, TypeError) as exc:
        db.session.rollback()
        flash_error(str(exc))
        return redirect(url_for("portfolio_terminal.holdings_workflow"))
    flash_ok("Cash movement saved.")
    return htmx_redirect(url_for("portfolio_terminal.holdings_workflow"))


@bp.post("/import/preview")
@requires_role("member")
def import_preview():
    f = request.files.get("file")
    if f is None or not f.filename:
        flash_error("Choose a CSV file to preview")
        return redirect(url_for("portfolio_terminal.holdings_workflow"))
    try:
        text = decode_csv_upload(f.read())
        preview = preview_csv(text)
    except ImportLimitError as exc:
        flash_error(str(exc))
        return redirect(url_for("portfolio_terminal.holdings_workflow")), 400
    except UnicodeDecodeError:
        flash_error("CSV must be UTF-8")
        return redirect(url_for("portfolio_terminal.holdings_workflow"))
    preview["csv_text"] = text
    book = ensure_default_book()
    db.session.commit()
    holdings = _holdings()
    txns = _txns()
    accounts = db.session.execute(Account.scoped().order_by(Account.name)).scalars().all()
    movements = db.session.execute(CashMovement.scoped()).scalars().all()
    return render_template(
        "portfolio/holdings.html", book=book, holdings=holdings, accounts=accounts,
        movements=movements, cash_kinds=CASH_KINDS,
        cash_kind_choices=[(k, k) for k in CASH_KINDS if k != "transfer_in"],
        recon=reconcile_book(holdings, txns),
        cash_map=cash_by_account(movements),
        nav=book_nav(holdings, load_price_book(holdings, txns, date.today()),
                     load_fx_book(current_workspace_id()), movements, date.today()),
        can_write=True, preview=preview)


@bp.post("/import/confirm")
@requires_role("member")
def import_confirm():
    text = request.form.get("csv_text") or ""
    preview = preview_csv(text)
    if preview["format"] == "unknown":
        flash_error("; ".join(preview["errors"]))
        return redirect(url_for("portfolio_terminal.holdings_workflow"))
    native = text if preview["format"] == "native" else rows_to_native_csv(preview["rows"])
    try:
        result = import_transactions_csv(native, commit=True)
    except ImportLimitError as exc:
        flash_error(str(exc))
        return redirect(url_for("portfolio_terminal.holdings_workflow")), 400
    flash_ok(f"Imported {result['added']} rows; {result['skipped']} already stored.")
    if result["errors"]:
        flash_error("; ".join(result["errors"][:5]))
    return redirect(url_for("portfolio_terminal.holdings_workflow"))


@bp.get("/research")
@requires_role("viewer")
def research_workflow():
    holdings = _holdings()
    allocation = convert_allocation_usd(
        holding_allocation(holdings), load_fx_book(current_workspace_id()), date.today())
    pro = assemble(holdings, allocation)
    returns = workspace_returns(current_workspace_id())
    txns = _txns()
    as_of = date.today()
    book = load_price_book(holdings, txns, as_of)
    start = min((t.date for t in txns if t.date <= as_of), default=as_of)
    dates = []
    day = start
    while day <= as_of:
        dates.append(day)
        day = day.fromordinal(day.toordinal() + 1)
    points = portfolio_points(holdings, txns, lambda h, d: book.price(h, d)[0], dates)
    nav_values = [p["value"] for p in points]
    metrics = metrics_from_nav(nav_values) if len(nav_values) >= 2 else None
    class_rows = [{"value": r["value"], "asset": r["holding"].asset_class,
                   "sector": r["holding"].sector, "geo": r["holding"].geography,
                   "ccy": r["holding"].currency or "USD",
                   "liq": r["holding"].liquidity or "unknown"}
                  for r in allocation["rows"]]
    journal = db.session.execute(
        JournalEntry.scoped().order_by(JournalEntry.id.desc()).limit(100)).scalars().all()
    benchmarks = db.session.execute(Benchmark.scoped().order_by(Benchmark.id)).scalars().all()
    bench_return = None
    if returns.get("total") and returns["total"].get("twr") is not None:
        bench_return = returns["total"]["twr"]
    return render_template(
        "portfolio/research.html", tiles=research_tiles(), metrics=metrics, pro=pro,
        returns=returns, journal=journal, journal_kinds=JOURNAL_KINDS,
        journal_kind_choices=[(k, k) for k in JOURNAL_KINDS],
        benchmarks=benchmarks, bench_return=bench_return,
        by_sector=concentration(class_rows, "sector"),
        by_geo=concentration(class_rows, "geo"),
        by_ccy=concentration(class_rows, "ccy"),
        by_liq=concentration(class_rows, "liq"),
        can_write=require_write())


@bp.post("/research/journal")
@requires_role("member")
def add_journal():
    try:
        title = form_str("title", required=True, max_len=200)
        kind = form_str("kind") or "note"
        review = parse_date("review_on", required=False)
        decided = parse_date("decided_on", required=False)
        db.session.add(JournalEntry(
            workspace_id=current_workspace_id(), kind=kind, title=title,
            thesis_label=form_str("thesis_label", max_len=80),
            body=form_str("body", max_len=5000),
            assumptions=form_str("assumptions", max_len=5000),
            invalidation=form_str("invalidation", max_len=5000),
            target_allocation=form_str("target_allocation", max_len=500),
            decided_on=decided, review_on=review,
            notes=form_str("notes", max_len=5000)))
        db.session.commit()
    except (ValueError, TypeError) as exc:
        db.session.rollback()
        flash_error(str(exc))
        return redirect(url_for("portfolio_terminal.research_workflow"))
    flash_ok("Journal entry saved.")
    return htmx_redirect(url_for("portfolio_terminal.research_workflow"))


@bp.get("/risk")
@requires_role("viewer")
def risk_workflow():
    holdings = _holdings()
    scenarios = db.session.execute(Scenario.scoped().order_by(Scenario.id).limit(100)).scalars().all()
    stressed = []
    for scenario in scenarios:
        stressed.append(stress_allocation(holdings, scenario))
    replay = None
    start = request.args.get("start")
    end = request.args.get("end")
    if start and end:
        try:
            start_d, end_d = date.fromisoformat(start), date.fromisoformat(end)
            txns = _txns()
            replay = replay_window(holdings, load_price_book(holdings, txns, end_d), start_d, end_d)
        except ValueError:
            flash_error("Replay dates must be YYYY-MM-DD")
    leverage = None
    if request.args.get("collateral"):
        try:
            leverage = leverage_snapshot(
                request.args.get("collateral"), request.args.get("debt") or 0,
                request.args.get("maintenance") or 25, shock_pct=request.args.get("shock") or 0)
        except ValueError as exc:
            flash_error(str(exc))
    return render_template(
        "portfolio/risk.html", scenarios=scenarios, stressed=stressed, replay=replay,
        leverage=leverage, can_write=require_write(),
        start=start or "", end=end or "")
