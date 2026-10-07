"""C5 respin (Reviewer M1): sells can never take a holding below zero shares; symbols are
upper-cased; a symbol held in two accounts needs an account cell; negative legacy data is flagged."""
from datetime import date
from io import BytesIO

from platform_app.apps.portfolio.import_transactions import import_transactions_csv
from platform_app.apps.portfolio.ledger import check_new_trades
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.models.transaction import Transaction
from platform_app.apps.portfolio.returns import workspace_returns

HEADER = "date,symbol,kind,quantity,price,amount,notes\n"
URL = "/api/v1/portfolio/transactions"


def _import(app, body, header=HEADER):
    with app.test_request_context("/"):
        return import_transactions_csv(header + body)


def _holdings(db):
    return {h.symbol: h for h in db.session.execute(db.select(Holding)).scalars()}


def test_reviewer_repro_oversell_line_is_rejected(app, db):
    """The exact repro: a lone sell must not create a holding at -50."""
    r = _import(app, "2025-01-02,OOPS,sell,50,10,,typo\n")
    assert r["added"] == 0 and r["holdings_created"] == 0 and r["rejected"] == 1
    assert any(e.startswith("line 2: sell of 50 OOPS on 2025-01-02 would take the holding below zero")
               for e in r["errors"]), r["errors"]
    assert db.session.execute(db.select(Holding)).scalars().first() is None
    assert db.session.execute(db.select(Transaction)).scalars().first() is None


def test_same_day_buy_then_sell_in_either_file_order(app, db):
    """Buys replay first within a day, so a sell listed above its same-day buy is fine."""
    r = _import(app, "2025-03-03,SAME,sell,4,11,,\n2025-03-03,SAME,buy,10,10,,\n")
    assert r["added"] == 2 and r["rejected"] == 0 and r["holdings_created"] == 1
    assert _holdings(db)["SAME"].quantity == 6.0


def test_partial_export_sell_before_buy_is_rejected(app, db):
    """A broker export that starts mid-history: the sell dated before any buy is rejected with
    its line number; the later buy still creates the holding."""
    r = _import(app, "2025-01-10,PART,sell,5,20,,\n2025-02-01,PART,buy,8,21,,\n")
    assert r["added"] == 1 and r["rejected"] == 1
    assert any(e.startswith("line 2: sell of 5 PART on 2025-01-10") for e in r["errors"])
    h = _holdings(db)["PART"]
    assert h.quantity == 8.0
    assert [t.kind for t in db.session.execute(db.select(Transaction)).scalars()] == ["buy"]


def test_new_sell_against_stored_rows_and_later_stored_sell(app, db):
    """Stored: buy 10 (Jan), sell 10 (Mar). A new sell of 5 in Feb would leave Mar at -5: rejected.
    A full exit to zero is allowed on an existing holding."""
    _import(app, "2025-01-02,STO,buy,10,10,,\n2025-03-01,STO,sell,10,12,,\n")
    r = _import(app, "2025-02-01,STO,sell,5,11,,\n")
    assert r["added"] == 0 and r["rejected"] == 1 and "line 2: sell of 5 STO" in r["errors"][0]


def test_net_zero_new_symbol_creates_no_holding(app, db):
    r = _import(app, "2025-01-02,ZERO,buy,3,10,,\n2025-02-02,ZERO,sell,3,12,,\n2025-02-03,ZERO,dividend,,,1,\n")
    assert r["holdings_created"] == 0 and r["added"] == 0
    assert any("ZERO would have 0 shares" in e and "no holding created" in e for e in r["errors"])
    assert db.session.execute(db.select(Holding)).scalars().first() is None


def test_api_create_rejects_oversell(client, db, member, token_for):
    h = Holding(symbol="API-S", quantity=2.0)
    db.session.add(h)
    db.session.commit()
    hm = token_for(member)
    assert client.post(URL, json={"holding_id": h.id, "date": "2025-01-02", "kind": "buy", "quantity": 2,
                                  "price": 10}, headers=hm).status_code == 201
    r = client.post(URL, json={"holding_id": h.id, "date": "2025-01-03", "kind": "sell", "quantity": 3,
                               "price": 11}, headers=hm)
    assert r.status_code == 422 and "below zero" in str(r.json)
    r = client.post(URL, json={"holding_id": h.id, "date": "2025-01-01", "kind": "sell", "quantity": 1,
                               "price": 9}, headers=hm)
    assert r.status_code == 422           # dated before the buy
    assert client.post(URL, json={"holding_id": h.id, "date": "2025-01-03", "kind": "sell", "quantity": 2,
                                  "price": 11}, headers=hm).status_code == 201   # exact exit is fine
    assert len(db.session.execute(db.select(Transaction)).scalars().all()) == 2


def test_form_rejects_oversell(client, login, member, db):
    h = Holding(symbol="FORM-S", quantity=1.0)
    db.session.add(h)
    db.session.commit()
    login(member)
    r = client.post("/portfolio/transactions", data={"holding_id": h.id, "date": "2025-01-02", "kind": "sell",
                                                     "quantity": "1", "price": "5"}, follow_redirects=True)
    assert "would take the holding below zero" in r.get_data(as_text=True)
    assert db.session.execute(db.select(Transaction)).scalars().first() is None


def test_import_page_reports_rejected(client, login, member, db):
    login(member)
    body = (HEADER + "2025-01-02,OOPS,sell,50,10,,typo\n").encode()
    html = client.post("/portfolio/transactions/import", data={"file": (BytesIO(body), "x.csv")},
                       content_type="multipart/form-data", follow_redirects=True).get_data(as_text=True)
    assert "0 added, 1 rejected" in html and "line 2: sell of 50 OOPS" in html


def test_symbols_are_upper_cased_and_match(app, db):
    db.session.add(Holding(symbol="AAPL", quantity=5.0))
    db.session.commit()
    r = _import(app, "2025-01-02,aapl,buy,5,100,,\n")
    assert r["holdings_created"] == 0 and r["added"] == 1
    r = _import(app, "2025-01-02,msft,buy,1,300,,\n")
    assert r["holdings_created"] == 1 and "MSFT" in _holdings(db)


def test_symbol_in_two_accounts_needs_account_cell(app, db):
    db.session.add_all([Holding(symbol="VTI", account="IRA", quantity=1.0),
                        Holding(symbol="VTI", account="Brokerage", quantity=2.0)])
    db.session.commit()
    r = _import(app, "2025-01-02,VTI,buy,1,200,,\n")
    assert r["added"] == 0 and any(
        e.startswith("line 2: VTI is held in 2 accounts (Brokerage, IRA)") for e in r["errors"])
    r = _import(app, "2025-01-02,VTI,buy,1,200,,,ira\n",
                header="date,symbol,kind,quantity,price,amount,notes,account\n")
    assert r["added"] == 1
    t = db.session.execute(db.select(Transaction)).scalar_one()
    assert t.holding.account == "IRA"
    r = _import(app, "2025-01-02,VTI,buy,3,200,,,Roth\n",
                header="date,symbol,kind,quantity,price,amount,notes,account\n")
    assert r["holdings_created"] == 1
    assert len(db.session.execute(db.select(Holding).where(Holding.symbol == "VTI")).scalars().all()) == 3


def test_holdings_csv_import_upper_cases_and_matches(client, login, member, db):
    db.session.add(Holding(symbol="QQQ", quantity=1.0))
    db.session.commit()
    login(member)
    client.post("/portfolio/holdings/import", data={"file": (BytesIO(b"symbol,quantity\nqqq,4\n"), "h.csv")},
                content_type="multipart/form-data")
    rows = db.session.execute(db.select(Holding).where(db.func.upper(Holding.symbol) == "QQQ")).scalars().all()
    assert len(rows) == 1 and rows[0].quantity == 4.0 and rows[0].symbol == "QQQ"


def test_returns_flag_negative_legacy_shares(app, db):
    """Rows written before the ledger check (inserted directly here) still sell more than was
    bought: returns flag it instead of a silent None."""
    h = Holding(symbol="LEG", quantity=-3.0)
    db.session.add(h)
    db.session.flush()
    db.session.add_all([
        Transaction(holding_id=h.id, workspace_id=h.workspace_id, date=date(2025, 1, 2), kind="buy",
                    quantity=2.0, price=10.0),
        Transaction(holding_id=h.id, workspace_id=h.workspace_id, date=date(2025, 2, 2), kind="sell",
                    quantity=5.0, price=10.0)])
    db.session.commit()
    out = workspace_returns(h.workspace_id, as_of=date(2025, 3, 1))
    row = out["rows"][0]
    assert row["net_shares"] == -3.0 and row["negative_shares"] is True and out["negative_count"] == 1


def test_negative_warning_on_page(client, login, viewer, db, app):
    test_returns_flag_negative_legacy_shares(app, db)
    login(viewer)
    html = client.get("/portfolio/").get_data(as_text=True)
    assert "data-negative-warning" in html and "data-negative-shares" in html


def test_check_new_trades_unit():
    d = date(2025, 1, 1)
    buy = {"date": d, "kind": "buy", "quantity": 1}
    sell = {"date": d, "kind": "sell", "quantity": 1}
    sell2 = {"date": d, "kind": "sell", "quantity": 1}
    accepted, rejected = check_new_trades([], [sell, buy, sell2])
    assert accepted == [sell, buy] and rejected == [sell2]
