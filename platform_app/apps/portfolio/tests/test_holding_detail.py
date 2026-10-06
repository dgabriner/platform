"""Holding detail page and API (P4.3): allocation share, cost-basis badge, series chart,
workspace scenarios. Fixtures and seed only; no network."""
from platform_app.apps.portfolio.detail import holding_detail
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.models.scenario import Scenario
from platform_app.core.data.fake_seed import ensure_fake_series, fake_series_by_key
from platform_app.core.extensions import db as _db
from platform_app.core.testing import make_row
from platform_app.core.workspaces import ensure_default_workspace


def _holding(**kw):
    kw.setdefault("symbol", "DET-A")
    kw.setdefault("quantity", 10.0)
    kw.setdefault("cost_basis", 100.0)
    kw.setdefault("target_weight", 50.0)
    return make_row(Holding, **kw)


def _scenario(name="Rates fall (test)", **kw):
    return make_row(Scenario, name=name, horizon_months=12, rate_change_pct=-1.0,
                    inflation_pct=2.0, **kw)


def test_holding_detail_builder_allocation_and_scenarios(app):
    ensure_fake_series()
    series = fake_series_by_key().get("FAKE-SPY-DEMO")
    h = _holding(series_id=series.id if series else None, symbol="DET-A", quantity=10.0,
                 cost_basis=100.0, target_weight=60.0)
    _holding(symbol="DET-B", quantity=10.0, cost_basis=100.0, target_weight=40.0, series_id=None)
    sc = _scenario()
    d = holding_detail(h)
    assert d["holding"].id == h.id
    assert d["row"] is not None and d["row"]["weight"] is not None
    assert d["allocation_total"] > 0
    assert sc in d["scenarios"]
    if series:
        assert d["series"] is not None and d["series"].id == series.id


def test_holding_detail_cost_basis_badge_when_no_series(app):
    h = _holding(series_id=None, cost_basis=50.0, quantity=2.0)
    d = holding_detail(h)
    assert d["series"] is None
    assert d["row"]["price_source"] == "cost_basis"
    assert d["row"]["price_note"]


def test_detail_page_shows_allocation_chart_scenarios(client, login, viewer):
    ensure_fake_series()
    series = fake_series_by_key().get("FAKE-SPY-DEMO")
    h = _holding(series_id=series.id if series else None)
    _scenario("Sticky inflation (test)")
    login(viewer)
    r = client.get(f"/portfolio/holdings/{h.id}")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert f'data-holding-detail="{h.id}"' in html
    assert "data-detail-allocation" in html and "Allocation share" in html
    assert "Sticky inflation (test)" in html and "data-detail-scenarios" in html
    if series:
        assert "data-chart-panel" in html and f'data-series-id="{series.id}"' in html
    assert "/edit" not in html  # viewer


def test_member_sees_edit_link(client, login, member):
    h = _holding()
    login(member)
    html = client.get(f"/portfolio/holdings/{h.id}").get_data(as_text=True)
    assert f'href="/portfolio/holdings/{h.id}/edit"' in html


def test_detail_without_series_shows_cost_basis_badge(client, login, viewer):
    h = _holding(series_id=None, cost_basis=40.0, quantity=5.0)
    login(viewer)
    html = client.get(f"/portfolio/holdings/{h.id}").get_data(as_text=True)
    assert "data-no-series" in html
    assert 'data-cost-basis-badge' in html


def test_home_links_to_detail(client, login, viewer):
    h = _holding(symbol="LINK-ME")
    login(viewer)
    html = client.get("/portfolio/").get_data(as_text=True)
    assert f'href="/portfolio/holdings/{h.id}"' in html


def test_other_workspace_holding_is_404(client, login, viewer, make_workspace, scoped_token):
    other = make_workspace("other-ws")
    h = _holding(workspace_id=other.id, symbol="THEIRS")
    _scenario("Their scenario", workspace_id=other.id)
    login(viewer)
    assert client.get(f"/portfolio/holdings/{h.id}").status_code == 404
    assert client.get(f"/api/v1/portfolio/holdings/{h.id}/detail",
                      headers=scoped_token(["holdings:read"])).status_code == 404


def test_other_workspace_scenarios_stay_hidden(client, login, viewer, make_workspace):
    other = make_workspace("other-ws")
    h = _holding()
    _scenario("Mine only")
    _scenario("Their secret", workspace_id=other.id)
    login(viewer)
    html = client.get(f"/portfolio/holdings/{h.id}").get_data(as_text=True)
    assert "Mine only" in html and "Their secret" not in html


def test_auth_required(client, login, make_user):
    h = _holding()
    r = client.get(f"/portfolio/holdings/{h.id}")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert client.get(f"/api/v1/portfolio/holdings/{h.id}/detail").status_code == 401
    login(make_user("nobody@test.local", None))
    assert client.get(f"/portfolio/holdings/{h.id}").status_code == 403


def test_disabled_app_detail_is_404(app_with):
    on = app_with("portfolio")
    h = _holding()
    on.login(on.user("viewer-on@test.local", "viewer"))
    assert on.client.get(f"/portfolio/holdings/{h.id}").status_code == 200
    off = app_with("demo")
    h2 = _holding(symbol="OFF-H")
    off.login(off.user("owner-off@test.local", "owner"))
    assert off.client.get(f"/portfolio/holdings/{h2.id}").status_code == 404
    assert off.client.get(f"/api/v1/portfolio/holdings/{h2.id}/detail").status_code == 404


def test_api_detail_with_scoped_token(client, scoped_token):
    ensure_fake_series()
    series = fake_series_by_key().get("FAKE-SPY-DEMO")
    h = _holding(series_id=series.id if series else None, symbol="API-A")
    _scenario("API scenario")
    r = client.get(f"/api/v1/portfolio/holdings/{h.id}/detail",
                   headers=scoped_token(["holdings:read"], ceiling="viewer"))
    assert r.status_code == 200, r.json
    j = r.json
    assert j["holding"]["id"] == h.id and j["holding"]["symbol"] == "API-A"
    assert j["allocation"] is not None and j["allocation_total"] is not None
    assert any(s["name"] == "API scenario" for s in j["scenarios"])
    if series:
        assert j["series_key"] == series.key


def test_api_detail_needs_holdings_read(client, scoped_token):
    h = _holding()
    url = f"/api/v1/portfolio/holdings/{h.id}/detail"
    assert client.get(url, headers=scoped_token(["commodities:read"])).status_code == 403
    r = client.get(url, headers=scoped_token(["holdings:read"]))
    assert r.status_code == 200 and r.json["holding"]["id"] == h.id
