"""Research terminal: cash, FX, reconciliation, risk, leverage, import preview, pages."""
from datetime import date
from pathlib import Path

from platform_app.apps.portfolio.adapters import preview_csv
from platform_app.apps.portfolio.cash import cash_balance
from platform_app.apps.portfolio.fx import FxBook
from platform_app.apps.portfolio.leverage import leverage_snapshot
from platform_app.apps.portfolio.models.book import Account, CashMovement, Portfolio
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.reconcile import reconcile_holding
from platform_app.apps.portfolio.risk import hhi, max_drawdown, metrics_from_nav
from platform_app.core.testing import make_row

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
NAV = [100.0, 120.0, 90.0, 108.0, 96.0]


class _Move:
    def __init__(self, kind, amount, currency="USD", day=None, account_id=1):
        self.kind = kind
        self.amount = amount
        self.currency = currency
        self.date = day or date(2025, 1, 1)
        self.account_id = account_id


def test_cash_fixture_matches_hand_balance():
    rows = [
        _Move("deposit", 1000),
        _Move("withdrawal", 200),
        _Move("interest", 5),
        _Move("fee", 1),
    ]
    assert cash_balance(rows) == 804


def test_allocation_converts_mxn_cash_to_usd():
    from platform_app.apps.portfolio.allocation import convert_allocation_usd, holding_allocation
    holding = Holding(symbol="FAKE-MXN", quantity=20000, cost_basis=1, currency="MXN")
    allocation = holding_allocation([holding])
    assert allocation["total"] == 20000
    fx = FxBook({"MXN": [(date(2025, 1, 1), 0.05)]})
    converted = convert_allocation_usd(allocation, fx, date(2025, 1, 2))
    assert converted["total"] == 1000
    assert converted["rows"][0]["value"] == 1000


def test_fx_converts_eur_at_stored_rate():
    book = FxBook({"EUR": [(date(2025, 1, 1), 1.10)]})
    usd, source = book.to_usd(100, "EUR", date(2025, 1, 2))
    assert abs(usd - 110) < 1e-9
    assert source == "fx"
    missing, _ = book.to_usd(100, "JPY", date(2025, 1, 2))
    assert missing is None


def test_reconcile_keeps_snapshot_and_ledger():
    holding = Holding(symbol="AAA", quantity=12, account="Taxable")
    txns = [
        type("T", (), {"date": date(2025, 1, 2), "kind": "buy", "quantity": 10})(),
        type("T", (), {"date": date(2025, 1, 3), "kind": "buy", "quantity": 5})(),
        type("T", (), {"date": date(2025, 2, 1), "kind": "sell", "quantity": 2})(),
    ]
    row = reconcile_holding(holding, txns)
    assert row["snapshot_quantity"] == 12
    assert row["ledger_quantity"] == 13
    assert row["delta"] == -1
    assert row["mismatch"] is True
    assert holding.quantity == 12


def test_risk_fixture_matches_readme():
    metrics = metrics_from_nav(NAV)
    assert abs(metrics["max_drawdown"] - (-0.25)) < 1e-12
    assert abs(metrics["volatility"] - 3.6021212885989526) < 1e-9
    assert abs(metrics["sharpe"] - 0.6801547765075174) < 1e-9
    assert abs(metrics["sortino"] - 0.977109138244664) < 1e-9
    assert max_drawdown(NAV) == -0.25
    assert abs(hhi([50, 30, 20]) - 0.38) < 1e-12


def test_leverage_fixture_matches_hand_formula():
    out = leverage_snapshot(10000, 4000, 25, shock_pct=-10)
    assert out["equity"] == 6000
    assert abs(out["leverage"] - (10000 / 6000)) < 1e-12
    assert abs(out["ltv"] - 0.4) < 1e-12
    assert abs(out["drop_to_maintenance"] - (1 - 4000 / 7500)) < 1e-12
    assert out["shocked_equity"] == 5000
    assert "not verified" in out["note"]


def test_brokerage_and_crypto_preview_detect_duplicates_and_errors():
    brokerage = preview_csv((FIXTURES / "brokerage_sample.csv").read_text(encoding="utf-8"))
    assert brokerage["format"] == "brokerage"
    assert brokerage["duplicates"] == 1
    assert any(row["duplicate"] for row in brokerage["rows"])
    crypto = preview_csv((FIXTURES / "crypto_sample.csv").read_text(encoding="utf-8"))
    assert crypto["format"] == "crypto"
    assert len(crypto["rows"]) == 3
    bad = preview_csv("Timestamp,Transaction Type,Asset,Quantity Transacted,Spot Price at Transaction\n"
                      "2025-01-10,Buy,BTC,nan,40000\n")
    assert bad["errors"]
    unknown = preview_csv("foo,bar\n1,2\n")
    assert unknown["format"] == "unknown"


def test_preview_does_not_write(client, login, member, db):
    login(member)
    before = db.session.execute(db.select(Holding)).scalars().all()
    text = (FIXTURES / "brokerage_sample.csv").read_text(encoding="utf-8")
    response = client.post(
        "/portfolio/import/preview",
        data={"file": (__import__("io").BytesIO(text.encode()), "brokerage_sample.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'data-preview-format="brokerage"' in html
    after = db.session.execute(db.select(Holding)).scalars().all()
    assert len(after) == len(before)


def test_workflows_render_for_viewer(client, login, viewer, db):
    from platform_app.apps.portfolio import seed
    from platform_app.core.data.fake_seed import ensure_fake_series
    ensure_fake_series(commit=False)
    seed()
    db.session.commit()
    login(viewer)
    for path, marker in (
        ("/portfolio/", 'data-workflow="overview"'),
        ("/portfolio/holdings", 'data-workflow-page="holdings"'),
        ("/portfolio/research", 'data-workflow-page="research"'),
        ("/portfolio/risk", 'data-workflow-page="risk"'),
    ):
        html = client.get(path).get_data(as_text=True)
        assert marker in html
        assert "Analysis only" in html or "analysis only" in html.lower() or "Not advice" in html


def test_cash_rows_stay_in_workspace(client, login, viewer, make_workspace, db):
    other = make_workspace("other-ws")
    book = Portfolio(name="Mine", workspace_id=make_row(Holding, symbol="ZZZ", quantity=1).workspace_id)
    db.session.add(book)
    db.session.flush()
    account = Account(portfolio_id=book.id, name="Mine cash", workspace_id=book.workspace_id)
    db.session.add(account)
    db.session.flush()
    db.session.add(CashMovement(account_id=account.id, date=date(2025, 1, 1), kind="deposit",
                                amount=50, currency="USD", workspace_id=book.workspace_id))
    other_book = Portfolio(name="Theirs", workspace_id=other.id)
    db.session.add(other_book)
    db.session.flush()
    other_account = Account(portfolio_id=other_book.id, name="Their cash", workspace_id=other.id)
    db.session.add(other_account)
    db.session.flush()
    db.session.add(CashMovement(account_id=other_account.id, date=date(2025, 1, 1), kind="deposit",
                                amount=999, currency="USD", workspace_id=other.id))
    db.session.commit()
    login(viewer)
    html = client.get("/portfolio/holdings").get_data(as_text=True)
    assert "Their cash" not in html
    assert "999" not in html
