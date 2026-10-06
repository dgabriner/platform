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
# (symbol, name, account, quantity, cost_basis, fake_series_id, target_weight pct)
HOLDINGS = [
    ("FAKE-A", "Example Total Market Fund (fake)", "Example brokerage (fake)", 10.0, 100.0, "FAKE-SPY-DEMO", 60.0),
    ("FAKE-B", "Example Bond Fund (fake)", "Example brokerage (fake)", 25.0, 40.0, "FAKE-BOND-DEMO", 30.0),
    ("FAKE-C", "Example Energy Stock (fake)", "Example IRA (fake)", 5.0, 80.0, "FAKE-ENERGY-DEMO", 10.0),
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
        for symbol, name, account, qty, cost, fake_id, target in HOLDINGS:
            series = fake.get(fake_id)
            db.session.add(Holding(
                workspace_id=ws.id, symbol=symbol, name=name, account=account,
                quantity=qty, cost_basis=cost, series_id=series.id if series else None,
                target_weight=target, notes=FAKE_NOTE))
    if not db.session.execute(db.select(Scenario.id).filter_by(workspace_id=ws.id).limit(1)).first():
        for name, months, rate, inflation in SCENARIOS:
            db.session.add(Scenario(workspace_id=ws.id, name=name, horizon_months=months,
                                    rate_change_pct=rate, inflation_pct=inflation, notes=FAKE_NOTE))
