"""Home dashboard, phone nav, and example badges for fixture values."""
import re
from pathlib import Path

from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.core.example import SEED_NOTE, is_seed_text, row_badge
from platform_app.core.workspaces import ensure_default_workspace

BADGE = 'data-data-badge="example data"'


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
    portfolio = _card(html, "portfolio")
    assert portfolio.count("Sign in")
    assert "Analysis-only portfolio accounting, research, and risk lab." in portfolio  # test-change: portfolio research terminal description
    assert 'data-meta="example"' not in _card(html, "inbox")
    assert "data-home-brief" not in html


def test_homebase_anonymous_offers_sign_in_to_open_each_app(client):
    html = client.get("/homebase").data.decode()
    assert 'data-app="portfolio"' in html
    assert "Sign in to open" in html
    assert "/login?next=" in html


def test_home_signed_in_lists_every_app(client, login, owner):
    login(owner)
    html = client.get("/home").data.decode()
    for name in ("demo", "commodities", "portfolio", "realestate", "meals", "projects",
                 "worlddata", "watchlists", "alerts", "inbox"):
        assert f'data-home-card="{name}"' in html
    assert "No holdings yet" in _card(html, "portfolio")
    assert "No unread" in _card(html, "inbox")
    assert 'data-home-brief' in html
    assert "Start here" in html
    assert 'href="/notifications/"' in html
    assert "No unread" in html
    opportunities = _card(html, "opportunities")
    assert "Sign in to open this workspace." not in opportunities
    # test-change: opportunities now defines home_summary, so the signed-in card
    # shows workspace counts or the empty setup line, not the directory fallback.
    assert "Open this app." not in opportunities
    assert "No opportunities yet" in opportunities
    assert "Add a grant, loan, contract or job to start qualifying." in opportunities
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
    assert 'data-meta="example"' in mixed and BADGE in mixed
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
    assert "Example Wheat (fake)" in wheat and BADGE in wheat.split("</tr>", 1)[0]
    honey = html.split("Local honey", 1)[1].split("</tr>", 1)[0]
    assert BADGE not in honey


def test_fake_series_meta_example(app, db):
    from platform_app.core.data.fake_seed import ensure_fake_series
    rows = ensure_fake_series(commit=True)
    assert rows and all((s.meta or {}).get("example") is True for s in rows)
    assert row_badge(rows[0]).state == "example data"
    assert not is_seed_text("Office fund", "desk")
    assert not is_seed_text("Example Wheat (fake)")
    assert is_seed_text(SEED_NOTE)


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


def test_shared_css_uses_copper_header_palette(app, client):
    css = Path(app.static_folder, "css", "app.css").read_text()
    assert "--accent: #9a4a24" in css
    assert "--accent-dark: #6f3418" in css
    assert "header.top" in css
    assert "background: var(--accent);" in css
    # test-change: `/` is the brokerage site root, so the Platform stylesheet is checked on /home.
    # The cache key also changes because the home brief and directory cards add CSS.
    home = client.get("/home")
    assert home.status_code == 200
    assert b"/static/css/app.css?v=home-brief" in home.data


def test_form_focus_ring_uses_copper_accent(app):
    css = Path(app.static_folder, "css", "app.css").read_text()
    assert "box-shadow: 0 0 0 3px rgba(154, 74, 36, .18);" in css
    assert "rgba(29, 78, 69, .18)" not in css
    assert "--accent: #9a4a24" in css


def _current_nav_links(html):
    nav = html.split('id="site-nav"', 1)[1].split("</nav>", 1)[0]
    return re.findall(r"<a\b[^>]*aria-current=\"page\"[^>]*>", nav)


def test_nav_marks_aria_current_on_the_open_page_only(client, login, owner):
    login(owner)
    home = client.get("/home").data.decode()
    commodities = client.get("/commodities/").data.decode()
    home_current = _current_nav_links(home)
    commodities_current = _current_nav_links(commodities)
    assert len(home_current) == 1
    assert 'data-core-nav="home"' in home_current[0]
    assert len(commodities_current) == 1
    assert 'data-app="commodities"' in commodities_current[0]
    assert 'data-core-nav="home"' not in commodities_current[0]


def test_mobile_menu_keeps_checkbox_fallback_and_exposes_a_button(app, client):
    html = client.get("/home").data.decode()
    assert 'id="nav-toggle"' in html
    assert 'class="nav-toggle"' in html
    assert "data-nav-fallback" in html
    assert 'id="nav-toggle-btn"' in html
    assert 'aria-expanded="false"' in html
    assert 'aria-controls="site-nav"' in html
    assert 'aria-label="Open or close menu"' in html
    js = Path(app.static_folder, "js", "ui.js").read_text()
    assert "aria-expanded" in js
    assert "nav-toggle-btn" in js


def test_home_hero_has_space_before_dashboard_cards(app, client):
    html = client.get("/home").data.decode()
    hero_at = html.find('class="hero"')
    spacer_at = html.find('class="home-after-hero"')
    cards_at = html.find("data-home-dashboard")
    assert 0 <= hero_at < spacer_at < cards_at
    css = Path(app.static_folder, "css", "app.css").read_text()
    assert ".home-after-hero { margin-top: 20px; }" in css
    assert 'style="' not in html.split('class="home-after-hero"', 1)[1].split(">", 1)[0]


def _fixture_series(db, ext="FAKE-WHEAT-TEST"):
    from platform_app.core.models import Series
    s = Series(source="fake", external_id=ext, title="Wheat fixture", meta={"example": True})
    db.session.add(s)
    db.session.commit()
    return s


def _commodity_row(html, name):
    part = html.split('id="commodities-table"', 1)[1]
    return part.split(name, 1)[1].split("</tr>", 1)[0]


def test_own_wheat_without_series_gets_no_badge(client, login, owner, db):
    login(owner)
    ws = ensure_default_workspace()
    db.session.add(Commodity(workspace_id=ws.id, name="Wheat", category="grains", unit="bushel",
                             notes="my own contract"))
    db.session.commit()
    html = client.get("/commodities/").data.decode()
    assert BADGE not in _commodity_row(html, "Wheat")


def test_own_wheat_linked_to_fixture_series_gets_badge(client, login, owner, db):
    login(owner)
    ws = ensure_default_workspace()
    s = _fixture_series(db)
    db.session.add(Commodity(workspace_id=ws.id, name="Wheat", category="grains", unit="bushel",
                             notes="my own contract", series_id=s.id))
    db.session.commit()
    html = client.get("/commodities/").data.decode()
    assert BADGE in _commodity_row(html, "Wheat")
    basket = client.get("/commodities/basket").data.decode()
    row = basket.split('data-row="basket-commodity"', 1)[1].split("</tr>", 1)[0]
    assert ">Wheat<" in row and BADGE in row


def test_note_with_fake_text_gets_no_badge(client, login, owner, db):
    login(owner)
    ws = ensure_default_workspace()
    db.session.add(Commodity(workspace_id=ws.id, name="Rye", category="grains", unit="bushel",
                             notes="real price (fake news said otherwise) demo fixture"))
    db.session.add(Holding(workspace_id=ws.id, symbol="REAL", name="Real fund (fake",
                           quantity=1, cost_basis=5, notes="(fake"))
    db.session.commit()
    html = client.get("/commodities/").data.decode()
    assert BADGE not in _commodity_row(html, "Rye")
    port = client.get("/portfolio/").data.decode()
    assert BADGE not in port.split(">REAL<", 1)[1].split("</tr>", 1)[0]
    assert 'data-meta="example"' not in _card(client.get("/home").data.decode(), "portfolio")


def test_waiting_macro_row_gets_no_badge(client, login, owner, db):
    from platform_app.core.models import Series
    login(owner)
    db.session.add(Series(source="fake", external_id="FAKE-CRUDE-DEMO", title="Crude",
                          meta={"example": True}))
    db.session.commit()
    html = client.get("/portfolio/").data.decode()
    row = html.split('data-series-key', 1)[1].split("</tr>", 1)[0]
    assert "data-macro-waiting" in row and "Waiting" in row
    assert BADGE not in row and 'data-meta="example"' not in row


def test_failing_home_summary_still_renders_home(client, login, owner, monkeypatch):
    from platform_app.core import registry

    def boom(user):
        raise RuntimeError("card broke")

    monkeypatch.setattr(registry.app_package("projects"), "home_summary", boom, raising=False)
    login(owner)
    r = client.get("/home")
    assert r.status_code == 200
    html = r.data.decode()
    assert 'data-home-card="projects"' in html and 'data-home-card="portfolio"' in html
