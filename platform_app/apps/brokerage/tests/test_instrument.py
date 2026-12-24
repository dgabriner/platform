"""cp2: the deal page as an instrument page, the Market Book split view hooks, brokerage error
pages and the self-hosted fonts."""
import os
import re

from platform_app.apps.brokerage.views import _APP_DIR

FONTS = ("source-serif-4-latin-wght-normal.woff2", "inter-latin-wght-normal.woff2",
         "ibm-plex-mono-latin-400-normal.woff2", "ibm-plex-mono-latin-500-normal.woff2")


def deal_html(client, listing):
    r = client.get(f"/brokerage/deals/{listing.ref}")
    assert r.status_code == 200
    return r.data.decode()


def test_instrument_page_has_terms_next_step_and_scope(client, brk):
    seller = brk.member("seller", name="Olivia Ownername", company="Secretco Energy")
    listing = brk.listing(seller, energy_type="power", region="ERCOT", quantity=50000.0, price=42.0,
                          price_type="fixed", total_value=2100000.0)
    brk.login(client, brk.member("buyer"))
    html = deal_html(client, listing)
    assert f'data-instrument="{listing.ref}"' in html
    assert "Commercial terms" in html and "Next step" in html
    assert "not a firm or executable quote" in html
    assert "$2.10M notional" in html and "Asking" in html
    assert 'aria-label="Breadcrumb"' in html and 'href="/brokerage/deals?energy_type=power"' in html
    assert "Olivia Ownername" not in html and "Secretco Energy" not in html


def test_instrument_page_without_price_says_so(client, brk):
    seller = brk.member("seller")
    listing = brk.listing(seller, price=None, total_value=None, price_type="negotiable")
    brk.login(client, brk.member("buyer"))
    html = deal_html(client, listing)
    assert "No price listed" in html and "notional" not in html


def test_nearby_listings_are_context_only_and_anonymous(client, brk):
    seller = brk.member("seller", name="Nearby Sellername", company="Hiddenco")
    listing = brk.listing(seller, energy_type="power", region="PJM")
    other = brk.listing(seller, energy_type="power", region="PJM")
    elsewhere = brk.listing(seller, energy_type="power", region="CAISO")
    brk.login(client, brk.member("buyer"))
    html = deal_html(client, listing)
    assert "Also in the book" in html and "not directly comparable" in html
    assert f">{other.ref}<" in html and f">{elsewhere.ref}<" not in html
    assert "Nearby Sellername" not in html and "Hiddenco" not in html


def test_book_has_split_panel_hooks(client, brk):
    seller = brk.member("seller")
    brk.listing(seller)
    brk.login(client, brk.member("buyer"))
    html = client.get("/brokerage/deals").data.decode()
    assert 'class="cp-book-split"' in html and 'id="cp-book-panel"' in html and "data-panel-close" in html
    # rows stay plain links, so the book works without scripts and on phones
    assert re.search(r'<a class="brk-card brk-deal" href="/brokerage/deals/D-[A-Z0-9]{5}">', html)


def test_missing_deal_uses_the_brokerage_error_page(client, brk):
    brk.login(client, brk.member("buyer"))
    r = client.get("/brokerage/deals/D-ZZZZZ")
    html = r.data.decode()
    assert r.status_code == 404
    assert "Not Found" in html and "not shared with you" in html
    assert 'data-app="brokerage"' in html and "Market Book" in html


def test_forbidden_inside_brokerage_keeps_the_shell(client, brk):
    brk.login(client, brk.member("buyer"))
    r = client.get("/brokerage/manager")
    assert r.status_code == 403
    html = r.data.decode()
    assert "Forbidden" in html and 'data-app="brokerage"' in html


def test_fonts_are_self_hosted_small_and_licensed(client, brk):
    folder = os.path.join(_APP_DIR, "static", "fonts")
    for name in FONTS:
        path = os.path.join(folder, name)
        with open(path, "rb") as f:
            assert f.read(4) == b"wOF2", name
        assert os.path.getsize(path) < 80 * 1024, name
    for name in ("LICENSE-inter.txt", "LICENSE-source-serif-4.txt", "LICENSE-ibm-plex-mono.txt"):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            assert "SIL Open Font License" in f.read()
    css = client.get("/brokerage/static/brk.css").data.decode()
    assert css.count("@font-face") == 4 and "fonts.googleapis" not in css and "url(\"http" not in css
    brk.login(client, brk.member("buyer"))
    html = client.get("/brokerage/deals").data.decode()
    assert 'rel="preload" href="/brokerage/static/fonts/inter-latin-wght-normal.woff2" as="font"' in html
