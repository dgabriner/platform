"""Portfolio pro panels: chart, groups, gains, snapshot CSV, shocks."""
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.models.scenario import Scenario
from platform_app.apps.portfolio.models.shock import ScenarioShock


def test_home_shows_pro_panels_after_seed(client, login, viewer, db):
    from platform_app.apps.portfolio import seed
    from platform_app.core.data.fake_seed import ensure_fake_series
    ensure_fake_series(commit=True)
    seed()
    db.session.commit()
    login(viewer)
    html = client.get("/portfolio/").get_data(as_text=True)
    assert "data-performance-chart" in html
    assert "data-line-chart" in html
    assert "data-allocation-class" in html
    assert 'data-row="asset-class"' in html
    assert "data-allocation-thesis" in html
    assert 'data-row="thesis"' in html
    assert "data-gain-split" in html
    assert "data-income" in html
    assert 'data-hub-link="snapshot"' in html
    assert "data-fixture-badge" in html
    assert "Fixture data is for test and demo only" in html
    assert "Gain is value minus remaining cost basis (unrealized)." in html
    # test-change: demonstration book now has nine holdings.
    assert html.count('data-row="holding"') == 9


def test_snapshot_csv_stays_in_the_workspace(client, login, viewer, make_workspace, db):
    from platform_app.core.testing import make_row
    other = make_workspace("other-ws")
    make_row(Holding, symbol="MINE-SNAP", quantity=1, cost_basis=10)
    make_row(Holding, workspace_id=other.id, symbol="THEIRS-SNAP", quantity=1, cost_basis=10)
    login(viewer)
    response = client.get("/portfolio/snapshot/export")
    assert response.status_code == 200
    assert "text/csv" in response.mimetype
    body = response.get_data(as_text=True)
    assert "MINE-SNAP" in body
    assert "THEIRS-SNAP" not in body
    assert "portfolio-snapshot-" in response.headers["Content-Disposition"]


def test_member_adds_a_custom_shock(client, login, member, db):
    from platform_app.apps.portfolio import seed
    seed()
    db.session.commit()
    scenario = db.session.execute(
        db.select(Scenario).where(Scenario.name.contains("sticky inflation"))).scalar_one()
    login(member)
    response = client.post(
        f"/portfolio/scenarios/{scenario.id}/shocks",
        data={"factor": "shipping", "change_pct": "5", "thesis_label": "shipping"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    stored = db.session.execute(
        db.select(ScenarioShock).where(ScenarioShock.factor == "shipping")).scalar_one()
    assert stored.change_pct == 5
    assert stored.scenario_id == scenario.id
    html = response.get_data(as_text=True)
    assert "data-scenario-detail" in html and "data-row=\"shock\"" in html


def test_old_csv_does_not_clear_labels(app, db):
    from platform_app.apps.portfolio.import_csv import import_holdings_csv
    with app.test_request_context("/"):
        import_holdings_csv(
            "symbol,quantity,asset_class,thesis_label\nLBL,1,equity,oil\n", commit=True)
        import_holdings_csv("symbol,quantity\nLBL,4\n", commit=True)
    holding = db.session.execute(db.select(Holding).where(Holding.symbol == "LBL")).scalar_one()
    assert holding.quantity == 4
    assert holding.asset_class == "equity"
    assert holding.thesis_label == "oil"
