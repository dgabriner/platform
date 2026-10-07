"""Month-2: CSV holdings import and scenario stress page on seeded data."""
from pathlib import Path

from platform_app.apps.portfolio.import_csv import import_holdings_csv, parse_holdings_csv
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
    syms = {h.symbol for h in db.session.execute(db.select(Holding)).scalars()}
    assert "FAKE-CSV-A" in syms and "FAKE-CSV-B" in syms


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
