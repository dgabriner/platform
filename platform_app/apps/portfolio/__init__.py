"""Macro Portfolio Planner (portfolio app).

Plan a stock portfolio against macro scenarios. The shell has two workspace-scoped tables:
holdings (pf_holdings) and macro scenarios (pf_scenarios). Prices and macro series arrive with
the Phase 2 connectors (Tiingo, FRED). Analysis only: no trade execution, not advice. See README.md.
"""
from platform_app.core.manifest import AppManifest, NavItem

APP = AppManifest(
    name="portfolio",
    title="Macro Portfolio Planner",
    description="Plan a stock portfolio against macro scenarios: holdings, allocation and what-ifs.",
    nav=[NavItem("Portfolio", "portfolio.home", login_required=True)],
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
]
# C5 demo transactions for the fake holdings: (symbol, days before today, kind, quantity, amount).
# Buy and sell prices are the linked fake series' close on that day (cost basis if none), so the
# net shares match HOLDINGS (A 6+6-2=10, B 30-5=25, C 5) and the returns section has data.
TRANSACTIONS = [
    ("FAKE-A", 360, "buy", 6.0, None), ("FAKE-A", 270, "buy", 6.0, None),
    ("FAKE-A", 180, "dividend", None, 4.0), ("FAKE-A", 90, "sell", 2.0, None),
    ("FAKE-B", 360, "buy", 30.0, None), ("FAKE-B", 180, "sell", 5.0, None),
    ("FAKE-B", 90, "dividend", None, 6.5),
    ("FAKE-C", 270, "buy", 5.0, None), ("FAKE-C", 270, "fee", None, 2.0),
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
    if not db.session.execute(db.select(Holding.id).filter_by(workspace_id=ws.id).limit(1)).first():
        for symbol, name, account, qty, cost, fake_id, target, asset_class, thesis in HOLDINGS:
            series = fake.get(fake_id)
            db.session.add(Holding(
                workspace_id=ws.id, symbol=symbol, name=name, account=account,
                quantity=qty, cost_basis=cost, series_id=series.id if series else None,
                target_weight=target, asset_class=asset_class, thesis_label=thesis,
                notes=FAKE_NOTE))
    _seed_transactions(ws)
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
