"""About (/brokerage/about): members only, every section present and labelled, figures that add up,
links from Account, the rail and the search dialog, no personal data."""
import re

import pytest

from platform_app.apps.brokerage import about

ABOUT = "/brokerage/about"
ME = "/brokerage/me"


def test_signed_out_goes_to_sign_in(client):
    r = client.get(ABOUT)
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_signed_in_non_member_sees_members_only(client, login, viewer):
    login(viewer)
    r = client.get(ABOUT)
    assert r.status_code == 403 and "Members only" in r.data.decode()


@pytest.mark.parametrize("role", ["buyer", "seller", "broker"])
def test_every_member_role_can_read_it(client, brk, role):
    brk.login(client, brk.member(role))
    r = client.get(ABOUT)
    assert r.status_code == 200
    html = r.data.decode()
    assert "<h1>About Counterparty</h1>" in html
    for section in ("glance", "what", "built", "cost", "traditional", "future", "method"):
        assert f'<section id="{section}"' in html and f'href="#{section}"' in html


def test_sections_say_what_is_measured_and_what_is_estimated(client, brk):
    brk.login(client, brk.member("buyer"))
    html = client.get(ABOUT).data.decode()
    measured = '<span class="cp-tag ok">Measured</span>'
    estimate = '<span class="cp-tag cp-est">Estimate</span>'
    for h, tag in (("h-glance", measured), ("h-built", measured), ("h-cost", measured),
                   ("h-trad", estimate), ("h-future", estimate)):
        heading = re.search(rf'<h2 id="{h}">(.*?)</h2>', html, re.S).group(1)
        assert tag in heading, h


def test_page_shows_the_content_and_the_totals(client, brk):
    brk.login(client, brk.member("buyer"))
    html = client.get(ABOUT).data.decode()
    for title, items in about.CAPABILITIES:
        assert f"<h3>{title}</h3>" in html
        for item in items:
            assert item.replace("'", "&#39;") in html
    assert f'data-cost-total="{about.COST_TOTAL}"' in html and f"${about.COST_TOTAL}</td>" in html
    assert f'data-effort-total="{about.EFFORT_TOTAL}"' in html
    assert f"{about.CODE_TOTAL:,}</td>" in html and f"{about.CALLS_TOTAL:,}</td>" in html
    for _feature, _days, broad, focused in about.ROADMAP:
        assert broad in html and focused in html
    assert "It does not execute, clear or settle trades" in html


def test_figures_add_up():
    assert sum(n for _part, n in about.CODE) == about.CODE_TOTAL
    assert sum(d for *_rest, d in about.COST_PHASES) == about.COST_TOTAL
    assert sum(c for _p, _w, c, _d in about.COST_PHASES) == about.CALLS_TOTAL
    assert sum(p for _what, p in about.COST_KINDS) == 100   # largest remainder rounding
    assert sum(d for _area, d in about.EFFORT) == about.EFFORT_BUILD
    assert about.EFFORT_BUILD + about.EFFORT_TESTS + about.EFFORT_MANAGEMENT == about.EFFORT_TOTAL
    assert 130 <= about.EFFORT_TOTAL <= 260

    def low_high(text):
        return [int(n.replace(",", "")) for n in re.findall(r"\$?([\d,]+)", text)[:2]]

    for col in (1, 2, 3):
        lows, highs = zip(*(low_high(row[col]) for row in about.ROADMAP))
        assert low_high(about.ROADMAP_TOTAL[col - 1]) == [sum(lows), sum(highs)]
        assert all(lo <= hi for lo, hi in zip(lows, highs))


def test_no_dashes_svg_script_or_personal_data(client, brk):
    member = brk.member("seller", name="Odile Vantablack", company="Vantablack Power")
    brk.login(client, member)
    html = client.get(ABOUT).data.decode()
    assert "\u2013" not in html and "\u2014" not in html
    assert "<svg" not in html and not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)
    assert "@" not in re.sub(r"<[^>]+>", "", html)                    # no email addresses in the text
    assert "Danny" not in html and "Gabriner" not in html
    assert "Odile Vantablack" not in html and "Vantablack Power" not in html


def test_account_page_links_to_it(client, brk):
    brk.login(client, brk.member("buyer"))
    html = client.get(ME).data.decode()
    assert '<h2 id="h-about">About Counterparty</h2>' in html
    assert f'href="{ABOUT}">What is built, what it cost, what comes next</a>' in html
    assert f"about ${about.COST_TOTAL} of AI compute" in html and f"{about.TEST_FUNCTIONS} automated tests" in html
    assert ">Manager<" not in html and 'href="/homebase"' not in html  # the Account page rule for non-managers


def test_rail_and_search_dialog_link_to_it(client, brk):
    brk.login(client, brk.member("buyer"))
    html = client.get("/brokerage/deals").data.decode()
    assert f'<p><a href="{ABOUT}">About Counterparty</a></p>' in html
    assert re.search(rf'<li data-filter-text="[^"]*about[^"]*"><a href="{ABOUT}">', html)


def test_brand_name_follows_configuration(app, client, brk):
    app.config.update(BROKERAGE_BRAND_NAME="Basis")
    brk.login(client, brk.member("buyer"))
    for url in (ABOUT, ME):
        html = client.get(url).data.decode()
        assert "About Basis" in html and "Counterparty" not in html, url
