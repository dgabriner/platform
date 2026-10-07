"""C5 acceptance: the sample portfolio's returns match the hand-checked spreadsheet.

fixtures/c5_sample/README.md shows the arithmetic for every expected number, worked out by hand
from transactions.csv and prices.csv. In short (as of 2025-12-31):

    AAA  gain 365 = 1560 + 360 - 1550 - 5;  simple 365/1550 = 23.55%
         TWR 1.1 x 1800/1650 x 1375/1440 x 1560/1380 - 1 = 29.53%
         Dietz 365 / (1000 + 550 x 274/363 - 360 x 183/363) = 29.59%
    BBB  gain 77;  simple 7.70%;  TWR 0.99 x 1052/980 x 795/780 - 1 = 8.32%;  Dietz 8.24%
    CCC  gain 400; 400/1100 = 36.36% for all three
    Book gain 842; simple 23.07%;  TWR 2090/2000 x 2820/2630 x 3627/3560 x 3855/3360 - 1 = 30.98%
         Dietz 842 / (2000 + 262,460/363) = 30.92%

"Within rounding": percents match to 2 decimals (|diff| <= 0.005 points), dollars to the cent.
"""
import csv
from datetime import date
from pathlib import Path

import pytest

from platform_app.apps.portfolio.import_transactions import import_transactions_csv
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.returns import workspace_returns

SAMPLE = Path(__file__).resolve().parents[1] / "fixtures" / "c5_sample"
AS_OF = date(2025, 12, 31)


def load_sample(app, db):
    """Import the sample transactions and store the sample prices as fake-source series."""
    from platform_app.core.data.observations import upsert_observations
    from platform_app.core.models import Series
    with app.test_request_context("/"):
        result = import_transactions_csv((SAMPLE / "transactions.csv").read_text(encoding="utf-8"))
    assert result["added"] == 9 and result["holdings_created"] == 3, result
    points = {}
    with (SAMPLE / "prices.csv").open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            points.setdefault(row["symbol"], []).append((date.fromisoformat(row["date"]), float(row["close"])))
    holdings = {h.symbol: h for h in db.session.execute(db.select(Holding)).scalars()}
    for sym, pts in points.items():
        s = Series(source="fake", external_id=f"PF-C5-{sym}", title=f"C5 sample {sym} (fake)", units="USD",
                   frequency="daily", meta={"fake": True})
        db.session.add(s)
        db.session.flush()
        upsert_observations(s.id, pts, commit=False)
        holdings[sym].series_id = s.id
    db.session.commit()
    return holdings


def expected_rows():
    with (SAMPLE / "expected_returns.csv").open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _assert_row(got, exp, label):
    for key, field in (("market_value", "market_value"), ("bought", "bought"), ("proceeds", "proceeds"),
                       ("dividends", "dividends"), ("fees", "fees"), ("gain", "gain")):
        assert round(got[key], 2) == pytest.approx(float(exp[field]), abs=0.005), (label, key)
    for key, field in (("simple", "simple_pct"), ("twr", "twr_pct"), ("mwr", "mwr_pct")):
        assert got[key] is not None, (label, key)
        assert abs(got[key] * 100 - float(exp[field])) <= 0.005, (label, key, got[key] * 100, exp[field])


def test_sample_returns_match_hand_checked_spreadsheet(app, db):
    holdings = load_sample(app, db)
    ws_id = holdings["AAA"].workspace_id
    out = workspace_returns(ws_id, as_of=AS_OF)
    rows = {r["holding"].symbol: r for r in out["rows"]}
    exp = expected_rows()
    assert {e["symbol"] for e in exp if e["scope"] == "holding"} == set(rows)
    for e in exp:
        if e["scope"] == "holding":
            got = rows[e["symbol"]]
            assert got["net_shares"] == pytest.approx(float(e["shares"]))
            assert got["price_source"] == "series"
            assert not got["quantity_mismatch"]   # import set holding quantity to net shares
            _assert_row(got, e, e["symbol"])
        else:
            _assert_row(out["total"], e, "portfolio")
    assert out["without_transactions"] == 0 and out["non_series_count"] == 0


def test_prices_after_as_of_are_ignored(app, db):
    """prices.csv has AAA 999 on 2026-01-05; as of 2025-12-31 it must not count, as of
    2026-01-05 it must."""
    holdings = load_sample(app, db)
    ws_id = holdings["AAA"].workspace_id
    aaa = next(r for r in workspace_returns(ws_id, as_of=AS_OF)["rows"] if r["holding"].symbol == "AAA")
    assert aaa["price"] == 130.0
    later = next(r for r in workspace_returns(ws_id, as_of=date(2026, 1, 5))["rows"]
                 if r["holding"].symbol == "AAA")
    assert later["price"] == 999.0 and later["market_value"] == pytest.approx(12 * 999.0)


def test_reimport_sample_is_idempotent(app, db):
    load_sample(app, db)
    with app.test_request_context("/"):
        again = import_transactions_csv((SAMPLE / "transactions.csv").read_text(encoding="utf-8"))
    assert again["added"] == 0 and again["skipped"] == 9 and again["holdings_created"] == 0


def test_returns_api_matches_spreadsheet_and_needs_scope(app, db, client, scoped_token):
    load_sample(app, db)
    url = "/api/v1/portfolio/returns?as_of=2025-12-31"
    assert client.get(url, headers=scoped_token(["holdings:read"])).status_code == 403
    r = client.get(url, headers=scoped_token(["transactions:read"]))
    assert r.status_code == 200, r.json
    total = next(e for e in expected_rows() if e["scope"] == "portfolio")
    assert abs(r.json["total"]["twr"] * 100 - float(total["twr_pct"])) <= 0.005
    assert abs(r.json["total"]["mwr"] * 100 - float(total["mwr_pct"])) <= 0.005
    assert {row["symbol"] for row in r.json["rows"]} == {"AAA", "BBB", "CCC"}
    assert client.get("/openapi.json").json["paths"]["/api/v1/portfolio/returns"]["get"][
        "x-required-scopes"] == ["transactions:read"]


def test_home_shows_returns_for_viewer(app, db, client, login, viewer):
    load_sample(app, db)
    login(viewer)
    html = client.get("/portfolio/").get_data(as_text=True)
    assert "data-returns-section" in html and html.count('data-row="return"') == 3
    assert 'data-row="return-total"' in html
    assert "data-create-form=\"transaction\"" not in html   # viewers get no write forms


def test_other_workspace_sees_no_returns(app, db, client, make_user, make_workspace, token_for):
    load_sample(app, db)
    other = make_workspace("other-ws")
    outsider = make_user("outsider@test.local", "owner", workspace=other)
    r = client.get("/api/v1/portfolio/returns", headers=token_for(outsider))
    assert r.status_code == 200 and r.json["rows"] == [] and r.json["total"] is None
