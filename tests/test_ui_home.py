"""Home dashboard, phone nav, and example badges for fixture values."""
import re
from pathlib import Path

from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.core.example import looks_like_example
from platform_app.core.workspaces import ensure_default_workspace


def _card(html, app):
    match = re.search(rf'data-home-card="{app}".{{0,500}}', html, re.S)
    assert match, app
    return match.group(0)


def test_home_anonymous_asks_to_sign_in(client):
    r = client.get("/home")
    assert r.status_code == 200
    html = r.data.decode()
    assert 'data-home-dashboard' in html
    assert 'data-core-nav="home"' in html
    assert 'class="nav-toggle"' in html
    assert 'id="nav-toggle"' in html
    assert _card(html, "portfolio").count("Sign in")
    assert 'data-meta="example"' not in _card(html, "inbox")


def test_home_signed_in_lists_every_app(client, login, owner):
    login(owner)
    html = client.get("/home").data.decode()
    for name in ("demo", "commodities", "portfolio", "realestate", "meals", "projects",
                 "worlddata", "watchlists", "alerts", "inbox"):
        assert f'data-home-card="{name}"' in html
    assert "No holdings yet" in _card(html, "portfolio")
    assert "No unread" in _card(html, "inbox")
    account = client.get("/dashboard").data.decode()
    assert 'data-home-dashboard' in account and "Your greetings" in account


def test_example_holding_is_badged_and_plain_holding_is_not(client, login, owner, db):
    login(owner)
    ws = ensure_default_workspace()
    db.session.add(Holding(workspace_id=ws.id, symbol="FUND", name="Office fund",
                           quantity=2, cost_basis=10, notes="desk"))
    db.session.commit()
    plain = _card(client.get("/home").data.decode(), "portfolio")
    assert "$20.00" in plain and 'data-meta="example"' not in plain

    db.session.add(Holding(
        workspace_id=ws.id, symbol="FAKE-B", name="Example Bond Fund (fake)",
        quantity=1, cost_basis=40,
        notes="Fake example row from flask seed. Replace with real data."))
    db.session.commit()
    mixed = _card(client.get("/home").data.decode(), "portfolio")
    assert 'data-meta="example"' in mixed and ">Example<" in mixed
    assert "not live prices" in mixed


def test_commodity_fixture_row_carries_visible_example_badge(client, login, owner, db):
    login(owner)
    ws = ensure_default_workspace()
    db.session.add(Commodity(workspace_id=ws.id, name="Example Wheat (fake)", category="grains",
                             unit="bushel", notes="Fake example row from flask seed. Replace with real data."))
    db.session.add(Commodity(workspace_id=ws.id, name="Local honey", category="bakery", unit="lb"))
    db.session.commit()
    html = client.get("/commodities/").data.decode()
    wheat = html.split('data-row="commodity"', 1)[1]
    assert "Example Wheat (fake)" in wheat and 'data-meta="example"' in wheat and ">Example<" in wheat
    honey = html.split("Local honey", 1)[1][:400]
    assert 'data-meta="example"' not in honey and ">Example<" not in honey


def test_fake_series_meta_example(app, db):
    from platform_app.core.data.fake_seed import ensure_fake_series
    rows = ensure_fake_series(commit=True)
    assert rows and all((s.meta or {}).get("example") is True for s in rows)
    assert looks_like_example(series=rows[0])
    assert not looks_like_example("Office fund", "desk")
    assert looks_like_example("Example Wheat (fake)")


def test_bls_demo_label_sets_meta_example(app, db):
    from platform_app.core.data.bls_demo_seed import DEMO_TITLE, _apply_demo_label
    from platform_app.core.models import Series
    series = Series(source="bls", external_id="CUUR0000SA0", title=DEMO_TITLE)
    db.session.add(series)
    db.session.commit()
    _apply_demo_label(series)
    assert series.meta["example"] is True


def test_phone_nav_css_keeps_tap_targets(app):
    css = Path(app.static_folder, "css", "app.css").read_text()
    assert "--tap: 44px" in css
    assert "overflow-x: clip" in css
    assert "@media (max-width: 800px)" in css
    assert ".nav-toggle-input:checked ~ nav.links" in css
