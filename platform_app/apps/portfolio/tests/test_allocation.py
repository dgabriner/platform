"""Portfolio allocation and rebalance suggestions (fake series, no network)."""
from platform_app.apps.portfolio.allocation import holding_allocation
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.core.data.fake_seed import ensure_fake_series, fake_series_by_key
from platform_app.core.extensions import db
from platform_app.core.testing import make_row


def test_allocation_weights_and_rebalance(app, db):
    ensure_fake_series(commit=True)
    fake = fake_series_by_key()
    a = make_row(Holding, symbol="FAKE-A", quantity=10, cost_basis=100,
                 series_id=fake["FAKE-SPY-DEMO"].id, target_weight=60)
    b = make_row(Holding, symbol="FAKE-B", quantity=25, cost_basis=40,
                 series_id=fake["FAKE-BOND-DEMO"].id, target_weight=40)
    result = holding_allocation([a, b])
    assert result["total"] > 0
    assert abs(sum(r["weight"] for r in result["rows"] if r["weight"] is not None) - 100) < 0.1
    assert all(r["suggestion"] is not None for r in result["rows"])
    assert result["pie"] and {p["name"] for p in result["pie"]} == {"FAKE-A", "FAKE-B"}


def test_home_shows_allocation(client, login, viewer, app, db):
    ensure_fake_series(commit=True)
    from platform_app.apps.portfolio import seed
    seed()
    db.session.commit()
    login(viewer)
    html = client.get("/portfolio/").data.decode()
    assert 'data-allocation' in html and "Rebalance" in html
    assert 'data-pie-chart' in html
