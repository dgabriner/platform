"""Macro Portfolio Planner (portfolio app).

Plan a stock portfolio against macro scenarios. The shell has two workspace-scoped tables:
holdings (pf_holdings) and macro scenarios (pf_scenarios). Prices and macro series arrive with
the Phase 2 connectors (Tiingo, FRED). Analysis only: no trade execution, not advice. See README.md.
"""
from platform_app.core.manifest import AppManifest, NavItem

APP = AppManifest(
    name="portfolio",
    title="Portfolio research terminal",
    description="Analysis-only portfolio accounting, research, and risk lab.",
    nav=[
        NavItem("Portfolio", "portfolio.home", login_required=True),
        NavItem("Holdings", "portfolio_terminal.holdings_workflow", login_required=True),
        NavItem("Research", "portfolio_terminal.research_workflow", login_required=True),
        NavItem("Risk Lab", "portfolio_terminal.risk_workflow", login_required=True),
    ],
    home_endpoint="portfolio.home",
    order=120,
    table_prefix="pf_",
)

FAKE_NOTE = "Fake example row from flask seed. Replace with real data."
# (symbol, name, account, quantity, cost_basis, fake_series_id, target_weight pct, asset_class, thesis)
HOLDINGS = [
    ("FAKE-A", "Example Total Market Fund (fake)", "Example brokerage (fake)", 10.0, 100.0, "FAKE-SPY-DEMO", 60.0, "equity", None),
    ("FAKE-B", "Example Bond Fund (fake)", "Example brokerage (fake)", 25.0, 40.0, "FAKE-BOND-DEMO", 30.0, "bond", "rates"),
    ("FAKE-C", "Example Energy Stock (fake)", "Example IRA (fake)", 5.0, 80.0, "FAKE-ENERGY-DEMO", 10.0, "equity", "oil"),
    ("FAKE-ETF", "Example Bond ETF (fake)", "Example brokerage (fake)", 20.0, 50.0, "FAKE-ETF-DEMO", None, "etf", "rates"),
    ("FAKE-BTC", "Example Bitcoin (fake)", "Example crypto (fake)", 0.25, 40000.0, "FAKE-BTC-DEMO", None, "crypto", "crypto"),
    ("FAKE-GLD", "Example Gold (fake)", "Example brokerage (fake)", 2.0, 1800.0, "FAKE-GOLD-DEMO", None, "commodity", "gold"),
    ("FAKE-USD", "Example USD cash (fake)", "Example cash (fake)", 2500.0, 1.0, "FAKE-USD-DEMO", None, "cash", None),
    ("FAKE-MXN", "Example MXN cash (fake)", "Example MXN cash (fake)", 20000.0, 1.0, "FAKE-MXN-DEMO", None, "cash", None),
    ("FAKE-UST", "Example Treasury note (fake)", "Example IRA (fake)", 10.0, 98.0, "FAKE-UST-DEMO", None, "bond", "rates"),
]
# Extra demo series created by portfolio seed (not the core fake_seed list).
DEMO_SERIES = (
    ("FAKE-ETF-DEMO", "Example Bond ETF (fake demo series)", "USD", 50.0),
    ("FAKE-BTC-DEMO", "Example Bitcoin (fake demo series)", "USD", 40000.0),
    ("FAKE-GOLD-DEMO", "Example gold (fake demo series)", "USD", 1800.0),
    ("FAKE-USD-DEMO", "Example USD cash (fake demo series)", "USD", 1.0),
    ("FAKE-MXN-DEMO", "Example MXN cash (fake demo series)", "MXN", 1.0),
    ("FAKE-UST-DEMO", "Example Treasury note (fake demo series)", "USD", 98.0),
    ("FAKE-USDMXN-DEMO", "Example USD/MXN (fake demo series)", "MXN per USD", 20.0),
    ("FAKE-DGS10-DEMO", "Example 10-year yield (fake demo series)", "percent", 4.0),
)
# C5 demo transactions for the fake holdings: (symbol, days before today, kind, quantity, amount).
# Buy and sell prices are the linked fake series' close on that day (cost basis if none), so the
# net shares match HOLDINGS (A 6+6-2=10, B 30-5=25, C 5) and the returns section has data.
TRANSACTIONS = [
    ("FAKE-A", 360, "buy", 6.0, None), ("FAKE-A", 270, "buy", 6.0, None),
    ("FAKE-A", 180, "dividend", None, 4.0), ("FAKE-A", 90, "sell", 2.0, None),
    ("FAKE-B", 360, "buy", 30.0, None), ("FAKE-B", 180, "sell", 5.0, None),
    ("FAKE-B", 90, "dividend", None, 6.5),
    ("FAKE-C", 270, "buy", 5.0, None), ("FAKE-C", 270, "fee", None, 2.0),
    ("FAKE-ETF", 200, "buy", 20.0, None), ("FAKE-BTC", 150, "buy", 0.25, None),
    ("FAKE-GLD", 120, "buy", 2.0, None), ("FAKE-USD", 360, "buy", 2500.0, None),
    ("FAKE-MXN", 360, "buy", 20000.0, None), ("FAKE-UST", 180, "buy", 10.0, None),
]
# (name, horizon_months, rate_change_pct, inflation_pct)
SCENARIOS = [
    ("Example: rates fall 1 point (fake)", 12, -1.0, 2.5),
    ("Example: sticky inflation (fake)", 24, 0.5, 4.0),
]


def seed():
    """Called by `flask seed` when the app is enabled: example holdings and scenarios in the
    default workspace, each only if that workspace has none yet (idempotent). Links holdings to
    fake price series and sets target weights for the allocation view."""
    from platform_app.apps.portfolio.models.holding import Holding
    from platform_app.apps.portfolio.models.scenario import Scenario
    from platform_app.core.data.fake_seed import fake_series_by_key
    from platform_app.core.extensions import db
    from platform_app.core.workspaces import ensure_default_workspace

    ws = ensure_default_workspace()
    fake = fake_series_by_key()
    fake.update(_ensure_demo_series())
    if not db.session.execute(db.select(Holding.id).filter_by(workspace_id=ws.id).limit(1)).first():
        for symbol, name, account, qty, cost, fake_id, target, asset_class, thesis in HOLDINGS:
            series = fake.get(fake_id)
            currency = "MXN" if symbol == "FAKE-MXN" else "USD"
            db.session.add(Holding(
                workspace_id=ws.id, symbol=symbol, name=name, account=account,
                quantity=qty, cost_basis=cost, series_id=series.id if series else None,
                target_weight=target, asset_class=asset_class, thesis_label=thesis,
                currency=currency, sector=_sector(symbol), geography=_geo(symbol),
                liquidity="daily" if asset_class != "cash" else "daily",
                quantity_source="snapshot", notes=FAKE_NOTE))
    _seed_transactions(ws)
    _seed_book(ws)
    if not db.session.execute(db.select(Scenario.id).filter_by(workspace_id=ws.id).limit(1)).first():
        for name, months, rate, inflation in SCENARIOS:
            db.session.add(Scenario(workspace_id=ws.id, name=name, horizon_months=months,
                                    rate_change_pct=rate, inflation_pct=inflation, notes=FAKE_NOTE))
    _seed_shocks(ws)


def _seed_transactions(ws):
    """Demo transactions for the fake holdings, only if the workspace has no transactions yet
    and the fake holdings exist (idempotent)."""
    from datetime import date, timedelta

    from platform_app.apps.portfolio.models.holding import Holding
    from platform_app.apps.portfolio.models.transaction import Transaction
    from platform_app.core.extensions import db
    from platform_app.core.models import Observation

    if db.session.execute(db.select(Transaction.id).filter_by(workspace_id=ws.id).limit(1)).first():
        return
    holdings = {h.symbol: h for h in db.session.execute(db.select(Holding).where(
        Holding.workspace_id == ws.id, Holding.symbol.in_({t[0] for t in TRANSACTIONS}))).scalars()}
    if len(holdings) != len({t[0] for t in TRANSACTIONS}):
        return
    today = date.today()
    for symbol, days, kind, qty, amount in TRANSACTIONS:
        h, d = holdings[symbol], today - timedelta(days=days)
        price = None
        if kind in ("buy", "sell"):
            if h.series_id is not None:
                price = db.session.execute(
                    db.select(Observation.value).where(Observation.series_id == h.series_id, Observation.date <= d)
                    .order_by(Observation.date.desc()).limit(1)).scalar()
            price = round(float(price if price is not None else h.cost_basis), 4)
        db.session.add(Transaction(workspace_id=ws.id, holding=h, date=d, kind=kind, quantity=qty,
                                   price=price, amount=amount, notes=FAKE_NOTE))


def home_summary(user):
    """Card for /home. Imported lazily so package load does not pull the card module."""
    from platform_app.apps.portfolio.home_card import build_home_card
    return build_home_card(user)


def _sector(symbol):
    return {"FAKE-C": "energy", "FAKE-BTC": "crypto", "FAKE-GLD": "materials",
            "FAKE-B": "rates", "FAKE-ETF": "rates", "FAKE-UST": "rates"}.get(symbol, "broad")


def _geo(symbol):
    return "MX" if symbol == "FAKE-MXN" else "US"


def _ensure_demo_series():
    """Create extra fake series used by the demonstration book. Idempotent."""
    from datetime import date, timedelta

    from platform_app.core.data.observations import upsert_observations
    from platform_app.core.extensions import db
    from platform_app.core.models import Series

    out = {}
    today = date.today()
    for external_id, title, units, base in DEMO_SERIES:
        series = db.session.execute(
            db.select(Series).filter_by(source="fake", external_id=external_id)).scalar()
        if series is None:
            series = Series(source="fake", external_id=external_id, title=title, units=units,
                            frequency="daily", meta={"fake": True, "example": True,
                                                     "note": "Synthetic demo series"})
            db.session.add(series)
            db.session.flush()
        points = [(today - timedelta(days=399 - i), round(base, 4)) for i in range(400)]
        upsert_observations(series.id, points, commit=False)
        out[external_id] = series
    return out


def _seed_book(ws):
    """Accounts, cash, FX, benchmark, and journal for the demonstration book. Idempotent."""
    from datetime import date, timedelta

    from platform_app.apps.portfolio.models.book import (
        Account, Benchmark, CashMovement, FxRate, JournalEntry, Portfolio,
    )
    from platform_app.apps.portfolio.models.holding import Holding
    from platform_app.core.extensions import db

    book = db.session.execute(
        db.select(Portfolio).filter_by(workspace_id=ws.id, name="Example household (fake)")).scalar()
    if book is None:
        book = Portfolio(workspace_id=ws.id, name="Example household (fake)", base_currency="USD",
                         notes=FAKE_NOTE)
        db.session.add(book)
        db.session.flush()
    names = {}
    for holding in db.session.execute(db.select(Holding).where(Holding.workspace_id == ws.id)).scalars():
        names[holding.account or "Unassigned"] = holding.currency or "USD"
    accounts = {}
    for name, currency in names.items():
        account = db.session.execute(db.select(Account).filter_by(
            workspace_id=ws.id, portfolio_id=book.id, name=name)).scalar()
        if account is None:
            kind = "crypto" if "crypto" in name.lower() else ("cash" if "cash" in name.lower() else "brokerage")
            account = Account(workspace_id=ws.id, portfolio_id=book.id, name=name, kind=kind,
                              currency=currency, notes=FAKE_NOTE)
            db.session.add(account)
            db.session.flush()
        accounts[name] = account
    for holding in db.session.execute(db.select(Holding).where(Holding.workspace_id == ws.id)).scalars():
        account = accounts.get(holding.account or "Unassigned")
        if account is not None:
            holding.portfolio_id = book.id
            holding.book_account_id = account.id
    today = date.today()
    if not db.session.execute(db.select(FxRate.id).filter_by(workspace_id=ws.id).limit(1)).first():
        db.session.add(FxRate(workspace_id=ws.id, currency="MXN", date=today, usd_per_unit=0.05,
                              source="example"))
        db.session.add(FxRate(workspace_id=ws.id, currency="EUR", date=today, usd_per_unit=1.10,
                              source="example"))
    cash = accounts.get("Example cash (fake)")
    brokerage = accounts.get("Example brokerage (fake)")
    if cash and not db.session.execute(db.select(CashMovement.id).filter_by(workspace_id=ws.id).limit(1)).first():
        db.session.add(CashMovement(workspace_id=ws.id, account_id=cash.id, date=today - timedelta(days=30),
                                    kind="deposit", amount=1000.0, currency="USD", notes=FAKE_NOTE))
        db.session.add(CashMovement(workspace_id=ws.id, account_id=cash.id, date=today - timedelta(days=20),
                                    kind="withdrawal", amount=200.0, currency="USD", notes=FAKE_NOTE))
        db.session.add(CashMovement(workspace_id=ws.id, account_id=cash.id, date=today - timedelta(days=10),
                                    kind="interest", amount=5.0, currency="USD", notes=FAKE_NOTE))
        db.session.add(CashMovement(workspace_id=ws.id, account_id=cash.id, date=today - timedelta(days=5),
                                    kind="fee", amount=1.0, currency="USD", notes=FAKE_NOTE))
        if brokerage:
            db.session.add(CashMovement(workspace_id=ws.id, account_id=cash.id, date=today - timedelta(days=3),
                                        kind="transfer_out", amount=100.0, currency="USD",
                                        counterparty_account_id=brokerage.id, notes=FAKE_NOTE))
            db.session.add(CashMovement(workspace_id=ws.id, account_id=brokerage.id, date=today - timedelta(days=3),
                                        kind="transfer_in", amount=100.0, currency="USD",
                                        counterparty_account_id=cash.id, notes=FAKE_NOTE))
    if not db.session.execute(db.select(Benchmark.id).filter_by(workspace_id=ws.id).limit(1)).first():
        db.session.add(Benchmark(workspace_id=ws.id, portfolio_id=book.id, name="Example equity index (fake)",
                                 symbol="FAKE-A", notes=FAKE_NOTE))
    if not db.session.execute(db.select(JournalEntry.id).filter_by(workspace_id=ws.id).limit(1)).first():
        db.session.add(JournalEntry(
            workspace_id=ws.id, kind="thesis", title="Example: duration still hedges a growth scare (fake)",
            thesis_label="rates", decided_on=today - timedelta(days=40),
            review_on=today + timedelta(days=20),
            assumptions="Example data. 10-year yield stays above 3 percent.",
            invalidation="A growth scare that fails to rally the bond sleeve.",
            target_allocation="Bonds 30 percent", body=FAKE_NOTE))


def _seed_shocks(ws):
    """Oil +30 and rates +1 on the sticky-inflation scenario only, once per workspace."""
    from platform_app.apps.portfolio.models.scenario import Scenario
    from platform_app.apps.portfolio.models.shock import ScenarioShock
    from platform_app.core.extensions import db

    if db.session.execute(db.select(ScenarioShock.id).filter_by(workspace_id=ws.id).limit(1)).first():
        return
    scenario = db.session.execute(
        db.select(Scenario).filter_by(workspace_id=ws.id).where(
            Scenario.name.contains("sticky inflation"))).scalar()
    if scenario is None:
        return
    db.session.add(ScenarioShock(
        workspace_id=ws.id, scenario=scenario, factor="oil", change_pct=30.0,
        thesis_label="oil_energy", notes=FAKE_NOTE))
    db.session.add(ScenarioShock(
        workspace_id=ws.id, scenario=scenario, factor="rates", change_pct=1.0,
        thesis_label="rates", notes=FAKE_NOTE))
