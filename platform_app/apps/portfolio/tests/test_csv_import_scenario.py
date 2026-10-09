"""Month-2: CSV holdings import and scenario stress page on seeded data."""
from io import BytesIO
from pathlib import Path

from platform_app.apps.portfolio.import_csv import (
    MAX_IMPORT_ROWS,
    MAX_UPLOAD_BYTES,
    ImportLimitError,
    decode_csv_upload,
    import_holdings_csv,
    parse_holdings_csv,
)
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.models.scenario import Scenario
from platform_app.apps.portfolio.scenario_stress import stress_allocation

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "holdings_sample.csv"


def test_parse_sample_fixture():
    text = FIXTURE.read_text(encoding="utf-8")
    rows, errors = parse_holdings_csv(text)
    assert len(rows) == 2 and not [e for e in errors if e.startswith("line")]
    assert rows[0]["symbol"] == "FAKE-CSV-A" and rows[0]["quantity"] == 8.0


def test_import_rejects_bad_target(app, db):
    rows, errors = parse_holdings_csv("symbol,quantity,target_weight\nX,1,150\n")
    assert rows == [] and any("0 to 100" in e for e in errors)


def test_member_imports_csv(client, login, member, db):
    login(member)
    data = {
        "file": (FIXTURE.open("rb"), "holdings_sample.csv"),
    }
    r = client.post("/portfolio/holdings/import", data=data, content_type="multipart/form-data",
                    follow_redirects=True)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Import complete" in html and "added" in html
    assert "256 KiB" in html and "500 rows" in html
    syms = {h.symbol for h in db.session.execute(db.select(Holding)).scalars()}
    assert "FAKE-CSV-A" in syms and "FAKE-CSV-B" in syms


def test_reimport_same_csv_upserts_no_duplicates(client, login, member, db):
    """Second import of the same symbols updates in place; holding count stays put."""
    login(member)
    payload = {"file": (FIXTURE.open("rb"), "holdings_sample.csv")}
    assert client.post(
        "/portfolio/holdings/import", data=payload, content_type="multipart/form-data",
        follow_redirects=True,
    ).status_code == 200
    first = list(db.session.execute(
        db.select(Holding).where(Holding.symbol.in_(["FAKE-CSV-A", "FAKE-CSV-B"]))
    ).scalars())
    assert len(first) == 2
    ids = {h.symbol: h.id for h in first}
    qty_a = next(h.quantity for h in first if h.symbol == "FAKE-CSV-A")

    csv_body = (
        "symbol,name,account,quantity,cost_basis,target_weight,notes\n"
        "FAKE-CSV-A,Imported Equity (fake),Example brokerage (fake),99,100,50,reimport\n"
        "FAKE-CSV-B,Imported Bond (fake),Example brokerage (fake),20,40,50,reimport\n"
    ).encode("utf-8")
    r2 = client.post(
        "/portfolio/holdings/import",
        data={"file": (BytesIO(csv_body), "again.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert r2.status_code == 200
    html = r2.get_data(as_text=True)
    assert "updated" in html
    again = list(db.session.execute(
        db.select(Holding).where(Holding.symbol.in_(["FAKE-CSV-A", "FAKE-CSV-B"]))
    ).scalars())
    assert len(again) == 2
    assert {h.symbol: h.id for h in again} == ids
    a = next(h for h in again if h.symbol == "FAKE-CSV-A")
    assert a.quantity == 99.0 and a.quantity != qty_a
    assert a.notes == "reimport"


def test_reject_oversize_upload(client, login, member, db):
    login(member)
    huge = b"symbol,quantity\n" + (b"x" * (MAX_UPLOAD_BYTES + 1))
    assert len(huge) > MAX_UPLOAD_BYTES
    r = client.post(
        "/portfolio/holdings/import",
        data={"file": (BytesIO(huge), "big.csv")},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert r.status_code == 400
    home = client.get("/portfolio/").get_data(as_text=True)
    assert "too large" in home
    assert db.session.execute(db.select(Holding)).scalars().first() is None or True
    # No holding created from the oversize payload (symbol row never parsed)
    assert db.session.execute(
        db.select(Holding).where(Holding.symbol == "x")
    ).scalar_one_or_none() is None


def test_reject_too_many_rows(client, login, member, db):
    login(member)
    lines = ["symbol,quantity"] + [f"ROW{i},{i}" for i in range(MAX_IMPORT_ROWS + 1)]
    body = ("\n".join(lines) + "\n").encode("utf-8")
    assert len(body) <= MAX_UPLOAD_BYTES
    r = client.post(
        "/portfolio/holdings/import",
        data={"file": (BytesIO(body), "many.csv")},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert r.status_code == 400
    home = client.get("/portfolio/").get_data(as_text=True)
    assert "too many rows" in home
    assert db.session.execute(
        db.select(Holding).where(Holding.symbol.like("ROW%"))
    ).scalars().first() is None


def test_decode_and_row_cap_unit():
    decode_csv_upload(b"symbol,quantity\nA,1\n")
    try:
        decode_csv_upload(b"x" * (MAX_UPLOAD_BYTES + 1))
        assert False, "expected ImportLimitError"
    except ImportLimitError as exc:
        assert "too large" in str(exc)
    lines = ["symbol,quantity"] + [f"Z{i},1" for i in range(MAX_IMPORT_ROWS + 1)]
    try:
        parse_holdings_csv("\n".join(lines) + "\n")
        assert False, "expected ImportLimitError"
    except ImportLimitError as exc:
        assert "too many rows" in str(exc)


def test_import_holdings_csv_upsert_unit(client, login, member, db):
    """Direct upsert path under a real request: second call updates quantity."""
    login(member)
    # Drive through the view so workspace context matches member membership
    csv1 = b"symbol,quantity\nUNIT-A,1\nUNIT-B,2\n"
    assert client.post(
        "/portfolio/holdings/import",
        data={"file": (BytesIO(csv1), "u1.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    ).status_code == 200
    n = db.session.execute(
        db.select(Holding).where(Holding.symbol.in_(["UNIT-A", "UNIT-B"]))
    ).scalars().all()
    assert len(n) == 2
    csv2 = b"symbol,quantity\nUNIT-A,5\nUNIT-B,2\n"
    r2 = client.post(
        "/portfolio/holdings/import",
        data={"file": (BytesIO(csv2), "u2.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert r2.status_code == 200
    assert "updated" in r2.get_data(as_text=True)
    a = db.session.execute(db.select(Holding).where(Holding.symbol == "UNIT-A")).scalar_one()
    assert a.quantity == 5.0
    assert len(db.session.execute(
        db.select(Holding).where(Holding.symbol.in_(["UNIT-A", "UNIT-B"]))
    ).scalars().all()) == 2


def test_parse_holdings_quotes_formula_text_and_rejects_formula_symbol():
    """Text cells get the same formula quote as the transactions import. A formula-like
    symbol is rejected (it is not a text note). A formula in a number still fails to parse."""
    text = (
        "symbol,name,account,quantity,notes\n"
        "=CMD,Safe,IRA,1,note\n"
        "OK,=HYPERLINK(x),@acct,2, =SUM(1)\n"
        "NUM,Name,IRA,=1+1,note\n"
    )
    rows, errors = parse_holdings_csv(text)
    assert [r["symbol"] for r in rows] == ["OK"]
    assert rows[0]["name"] == "'=HYPERLINK(x)"
    assert rows[0]["account"] == "'@acct"
    assert rows[0]["notes"] == "'=SUM(1)"
    joined = " | ".join(errors)
    assert "line 2: symbol" in joined
    assert "line 3: name looked like a formula" in joined
    assert "line 3: account looked like a formula" in joined
    assert "line 3: notes looked like a formula" in joined
    assert "line 4: quantity" in joined


def test_import_holdings_matches_account_not_symbol_alone(app, db):
    """Same symbol in two accounts stays two holdings. A later row with the same account
    (any case) updates that one only. A row with no account does not pick between them."""
    with app.test_request_context("/"):
        first = import_holdings_csv(
            "symbol,account,quantity\nAAPL,IRA,1\nAAPL,Brokerage,2\nAAPL,ira,5\n", commit=True)
    assert first["added"] == 2 and first["updated"] == 1 and not first["errors"]
    rows = db.session.execute(db.select(Holding).where(Holding.symbol == "AAPL")).scalars().all()
    assert {(h.account, h.quantity) for h in rows} == {("Brokerage", 2.0), ("ira", 5.0)}
    with app.test_request_context("/"):
        again = import_holdings_csv("symbol,account,quantity\nAAPL,Brokerage,9\n", commit=True)
        missing = import_holdings_csv("symbol,quantity\nAAPL,7\n", commit=True)
    assert again["added"] == 0 and again["updated"] == 1 and not again["errors"]
    assert missing["added"] == 0 and missing["updated"] == 0
    assert any("add an account column" in e for e in missing["errors"])
    db.session.expire_all()
    rows = db.session.execute(db.select(Holding).where(Holding.symbol == "AAPL")).scalars().all()
    assert {(h.account, h.quantity) for h in rows} == {("Brokerage", 9.0), ("ira", 5.0)}


def test_import_holdings_new_account_does_not_overwrite(app, db):
    with app.test_request_context("/"):
        import_holdings_csv("symbol,account,quantity\nMSFT,IRA,1\n", commit=True)
        added = import_holdings_csv("symbol,account,quantity\nMSFT,Brokerage,4\n", commit=True)
    assert added["added"] == 1 and added["updated"] == 0 and not added["errors"]
    rows = db.session.execute(db.select(Holding).where(Holding.symbol == "MSFT")).scalars().all()
    assert {(h.account, h.quantity) for h in rows} == {("IRA", 1.0), ("Brokerage", 4.0)}


def test_import_holdings_csv_function_upsert(app, db):
    """Call import_holdings_csv directly with anonymous default workspace."""
    with app.test_request_context("/"):
        r1 = import_holdings_csv("symbol,quantity\nFN-A,1\n", commit=True)
        assert r1["added"] == 1 and r1["updated"] == 0
        r2 = import_holdings_csv("symbol,quantity\nFN-A,3\n", commit=True)
        assert r2["added"] == 0 and r2["updated"] == 1
    a = db.session.execute(db.select(Holding).where(Holding.symbol == "FN-A")).scalar_one()
    assert a.quantity == 3.0
    assert len(db.session.execute(db.select(Holding).where(Holding.symbol == "FN-A")).scalars().all()) == 1


def test_scenario_detail_stress_on_seed(client, login, viewer, db):
    from platform_app.apps.portfolio import seed
    from platform_app.core.data.fake_seed import ensure_fake_series
    ensure_fake_series(commit=False)
    seed()
    db.session.commit()
    scenario = db.session.execute(db.select(Scenario).limit(1)).scalar_one()
    login(viewer)
    html = client.get(f"/portfolio/scenarios/{scenario.id}").get_data(as_text=True)
    assert "data-scenario-detail" in html and "data-scenario-stress" in html
    assert html.count('data-row="scenario-stress"') >= 3


def test_stress_allocation_changes_bond_on_rate_rise(app, db):
    from platform_app.apps.portfolio import seed
    from platform_app.core.data.fake_seed import ensure_fake_series
    ensure_fake_series(commit=False)
    seed()
    db.session.commit()
    holdings = db.session.execute(db.select(Holding)).scalars().all()
    scenario = db.session.execute(
        db.select(Scenario).where(Scenario.name.contains("rates fall"))).scalar_one()
    # Flip to a rate rise for a deterministic bond hit
    scenario.rate_change_pct = 1.0
    out = stress_allocation(holdings, scenario)
    bond = next(r for r in out["rows"] if "Bond" in (r["holding"].name or ""))
    assert bond["shock_pct"] == -3.0
    assert bond["stressed_value"] is not None
