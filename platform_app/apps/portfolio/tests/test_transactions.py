"""C5 transactions: model checks, API (roles, token scopes, workspace isolation), CSV import."""
from io import BytesIO

import pytest

from platform_app.apps.portfolio.import_csv import MAX_IMPORT_ROWS, MAX_UPLOAD_BYTES, ImportLimitError
from platform_app.apps.portfolio.import_transactions import parse_transactions_csv
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.models.transaction import Transaction, check_transaction

URL = "/api/v1/portfolio/transactions"


def _holding(db, symbol="TX-A", workspace_id=None):
    h = Holding(symbol=symbol, quantity=1.0, **({"workspace_id": workspace_id} if workspace_id else {}))
    db.session.add(h)
    db.session.commit()
    return h


def test_check_transaction_rules():
    assert check_transaction("BUY", 2, 10) == ("buy", 2.0, 10.0, None)
    assert check_transaction("dividend", amount=3) == ("dividend", None, None, 3.0)
    for bad in (("swap", 1, 1, None), ("buy", None, 10, None), ("sell", 1, 0, None),
                ("fee", None, None, -1), ("buy", float("inf"), 1, None)):
        with pytest.raises(ValueError):
            check_transaction(*bad)


def test_api_crud_and_roles(client, db, viewer, member, owner, token_for):
    h = _holding(db)
    body = {"holding_id": h.id, "date": "2025-01-02", "kind": "buy", "quantity": 2, "price": 10}
    assert client.post(URL, json=body).status_code == 401
    assert client.post(URL, json=body, headers=token_for(viewer)).status_code == 403
    r = client.post(URL, json=body, headers=token_for(member))
    assert r.status_code == 201, r.json
    assert r.json["symbol"] == "TX-A" and r.json["kind"] == "buy"
    tid = r.json["id"]
    assert any(t["id"] == tid for t in client.get(URL, headers=token_for(viewer)).json)
    assert client.get(f"{URL}?holding_id={h.id}", headers=token_for(viewer)).json[0]["id"] == tid
    assert client.delete(f"{URL}/{tid}", headers=token_for(member)).status_code == 403
    assert client.delete(f"{URL}/{tid}", headers=token_for(owner)).status_code == 204
    assert client.get(f"{URL}/{tid}", headers=token_for(owner)).status_code == 404


def test_api_validation(client, db, member, token_for):
    h = _holding(db)
    hm = token_for(member)
    assert client.post(URL, json={"holding_id": h.id, "date": "2025-01-02", "kind": "buy"},
                       headers=hm).status_code == 422          # buy needs quantity and price
    assert client.post(URL, json={"holding_id": h.id, "date": "2025-01-02", "kind": "fee"},
                       headers=hm).status_code == 422          # fee needs amount
    assert client.post(URL, json={"holding_id": h.id, "date": "2025-01-02", "kind": "swap", "amount": 1},
                       headers=hm).status_code == 422


def test_api_token_scopes(client, db, scoped_token):
    h = _holding(db)
    body = {"holding_id": h.id, "date": "2025-01-02", "kind": "dividend", "amount": 4}
    tr, tw = scoped_token(["transactions:read"]), scoped_token(["transactions:write"])
    assert client.post(URL, json=body, headers=tr).status_code == 403
    assert client.get(URL, headers=tw).status_code == 403
    assert client.get(URL, headers=scoped_token(["holdings:read"])).status_code == 403
    tid = client.post(URL, json=body, headers=tw).json["id"]
    assert client.get(f"{URL}/{tid}", headers=tr).status_code == 200
    assert client.delete(f"{URL}/{tid}", headers=scoped_token(["transactions:write"], ceiling="member")
                         ).status_code == 403
    paths = client.get("/openapi.json").json["paths"]
    assert paths[URL]["get"]["x-required-scopes"] == ["transactions:read"]
    assert paths[URL]["post"]["x-required-scopes"] == ["transactions:write"]


def test_api_workspace_isolation(client, db, member, make_user, make_workspace, token_for):
    other = make_workspace("other-ws")
    outsider = make_user("outsider@test.local", "owner", workspace=other)
    theirs = _holding(db, "THEIRS", workspace_id=other.id)
    hm, hx = token_for(member), token_for(outsider)
    body = {"holding_id": theirs.id, "date": "2025-01-02", "kind": "fee", "amount": 1}
    r = client.post(URL, json=body, headers=hm)
    assert r.status_code == 422 and "not found in this workspace" in str(r.json)
    tid = client.post(URL, json=body, headers=hx).json["id"]
    assert client.get(f"{URL}/{tid}", headers=hm).status_code == 404
    assert all(t["id"] != tid for t in client.get(URL, headers=hm).json)


def test_deleting_holding_deletes_its_transactions(db):
    h = _holding(db)
    from datetime import date
    db.session.add(Transaction(holding_id=h.id, workspace_id=h.workspace_id, date=date(2025, 1, 2),
                               kind="fee", amount=1.0))
    db.session.commit()
    db.session.delete(h)
    db.session.commit()
    assert db.session.execute(db.select(Transaction)).scalars().first() is None


def test_parse_formula_safety_and_errors():
    text = ("date,symbol,kind,quantity,price,amount,notes,extra\n"
            "2025-01-02,=CMD,buy,1,1,,,\n"           # formula-looking symbol: rejected
            "2025-01-02,OK,buy,=1+1,1,,,\n"           # formula in a number: rejected
            "01/02/2025,OK,buy,1,1,,,\n"              # bad date
            "2025-01-02,OK,buy,1,10,, =HYPERLINK(x),\n"
            "2025-01-03,OK,dividend,,,2.5,@SUM(1),\n")
    rows, errors = parse_transactions_csv(text)
    assert [r["kind"] for r in rows] == ["buy", "dividend"]
    assert rows[0]["notes"] == "'=HYPERLINK(x)" and rows[1]["notes"] == "'@SUM(1)"
    joined = " | ".join(errors)
    assert "line 2: symbol" in joined and "line 3: quantity" in joined and "line 4: date" in joined
    assert "ignored unknown column(s): extra" in joined
    assert parse_transactions_csv("symbol,kind\nA,buy\n")[1] == ["missing required column(s): date"]


def test_parse_row_cap():
    lines = ["date,symbol,kind,amount"] + [f"2025-01-02,R{i},fee,1" for i in range(MAX_IMPORT_ROWS + 1)]
    with pytest.raises(ImportLimitError, match="too many rows"):
        parse_transactions_csv("\n".join(lines) + "\n")


def test_member_imports_transactions_page(client, login, member, viewer, db):
    login(member)
    body = (b"date,symbol,kind,quantity,price,amount,notes\n"
            b"2025-01-02,PG-A,buy,3,10,,first\n2025-02-03,PG-A,sell,1,12,,\n2025-03-01,PG-A,dividend,,,1.5,\n")
    r = client.post("/portfolio/transactions/import", data={"file": (BytesIO(body), "tx.csv")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "3 added" in html and "1 holding created" in html
    h = db.session.execute(db.select(Holding).where(Holding.symbol == "PG-A")).scalar_one()
    assert h.quantity == 2.0
    assert "data-transactions-section" in html and html.count('data-row="transaction"') == 3
    r2 = client.post("/portfolio/transactions/import", data={"file": (BytesIO(body), "tx.csv")},
                     content_type="multipart/form-data", follow_redirects=True)
    assert "3 already stored" in r2.get_data(as_text=True)
    assert len(db.session.execute(db.select(Transaction)).scalars().all()) == 3


def test_viewer_cannot_import_transactions(client, login, viewer):
    login(viewer)
    assert client.post("/portfolio/transactions/import",
                       data={"file": (BytesIO(b"date,symbol,kind\n"), "x.csv")},
                       content_type="multipart/form-data").status_code == 403


def test_transactions_import_caps(client, login, member, db):
    login(member)
    huge = b"date,symbol,kind\n" + b"x" * (MAX_UPLOAD_BYTES + 1)
    r = client.post("/portfolio/transactions/import", data={"file": (BytesIO(huge), "big.csv")},
                    content_type="multipart/form-data")
    assert r.status_code == 400
    lines = ["date,symbol,kind,amount"] + [f"2025-01-02,R{i},fee,1" for i in range(MAX_IMPORT_ROWS + 1)]
    r = client.post("/portfolio/transactions/import",
                    data={"file": (BytesIO(("\n".join(lines) + "\n").encode()), "many.csv")},
                    content_type="multipart/form-data")
    assert r.status_code == 400
    assert db.session.execute(db.select(Transaction)).scalars().first() is None
    assert db.session.execute(db.select(Holding)).scalars().first() is None


def test_page_add_and_delete_transaction(client, login, member, db):
    h = _holding(db, "PG-B")
    login(member)
    r = client.post("/portfolio/transactions", data={"holding_id": h.id, "date": "2025-01-02", "kind": "buy",
                                                     "quantity": "1", "price": "9.5"}, follow_redirects=True)
    assert r.status_code == 200 and "Added buy" in r.get_data(as_text=True)
    t = db.session.execute(db.select(Transaction)).scalar_one()
    bad = client.post("/portfolio/transactions", data={"holding_id": h.id, "date": "2025-01-02",
                                                       "kind": "buy"}, follow_redirects=True)
    assert "quantity is required" in bad.get_data(as_text=True)
    assert client.post(f"/portfolio/transactions/{t.id}/delete").status_code in (200, 302)
    assert db.session.execute(db.select(Transaction)).scalars().first() is None


def test_admin_lists_transactions(client, login, owner, db):
    from datetime import date
    h = _holding(db)
    db.session.add(Transaction(holding_id=h.id, workspace_id=h.workspace_id, date=date(2025, 1, 2),
                               kind="dividend", amount=2.0))
    db.session.commit()
    login(owner)
    assert client.get("/admin/admin_pf_transactions/").status_code == 200
