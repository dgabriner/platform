"""Market at a glance: /brokerage/market and the market part of the home page."""
import datetime as dt
import re

import pytest
from flask import url_for

from platform_app.apps.brokerage import access
from platform_app.apps.brokerage import market_seed as seed
from platform_app.apps.brokerage.models.listing import Share
from platform_app.apps.brokerage.models.market import MarketRef
from platform_app.apps.brokerage.views import market as mkt
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

MARKET = "/brokerage/market"
HOME = "/brokerage/"


@pytest.fixture(autouse=True)
def _fast_hash(app):
    app.config["PASSWORD_HASH_METHOD"] = "pbkdf2:sha256:1"


def _kpi(html, name) -> str:
    m = re.search(rf'data-kpi="{name}"><b>([^<]*)</b>', html)
    assert m, f"no {name} tile"
    return m.group(1)


def _section(html, sid) -> str:
    m = re.search(rf'<section id="{sid}".*?</section>', html, re.S)
    assert m, f"no section {sid}"
    return m.group(0)


def _href(app, endpoint, **values) -> str:
    with app.test_request_context():
        return url_for(endpoint, **values).replace("&", "&amp;")


def _ref(ws_id, **kw):
    values = dict(name="RGGI allowance, Auction 74", region="OTHER", energy_type="carbon", value=38.52,
                  unit="$/short ton CO2", as_of="2026-12-02", source="RGGI Inc. auction results",
                  url="https://www.rggi.org/auctions/auction-results", confidence="high", note="Record high",
                  sort_order=10, is_sample=True)
    values.update(kw)
    row = MarketRef(workspace_id=ws_id, **values)
    db.session.add(row)
    db.session.commit()
    return row


# --- access ---------------------------------------------------------------------------------------
def test_market_needs_sign_in(client):
    r = client.get(MARKET)
    assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"]


def test_market_is_members_only(client, login, viewer, brk):
    brk.member("seller")  # the brokerage workspace exists
    login(viewer)
    r = client.get(MARKET)
    assert r.status_code == 403 and "Members only" in r.data.decode()


def test_market_page_has_no_inline_scripts(client, brk):
    m = brk.member("buyer")
    brk.listing(brk.member("seller"))
    brk.login(client, m)
    for url in (MARKET, HOME):
        html = client.get(url).data.decode()
        assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html), url
        assert " onclick=" not in html and "brk-market.css" in html


# --- KPIs -----------------------------------------------------------------------------------------
def test_overview_kpis(app, client, brk):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    brk.listing(seller, total_value=1_000_000.0)
    brk.listing(seller, total_value=2_500_000.0, is_sample=True)
    brk.listing(seller, price=None, total_value=None, created_at=utcnow() - dt.timedelta(days=10))
    brk.listing(seller, status="paused", total_value=9e9)
    closed = brk.listing(seller, status="closed", total_value=9e9)
    old = brk.listing(seller, status="withdrawn", total_value=9e9)
    brk.room(closed, buyer, stage="closed")
    brk.room(old, buyer, stage="declined")
    brk.room(brk.listing(seller, created_at=utcnow() - dt.timedelta(days=30)), buyer, stage="negotiating")
    kpi = mkt.overview(access.workspace_id())
    # active: two new, one unpriced from 10 days ago, one from 30 days ago (priced by default)
    assert kpi["active"] == 4 and kpi["priced"] == 3 and kpi["samples"] == 1
    assert kpi["notional"] == pytest.approx(1_000_000 + 2_500_000 + 50_000)
    assert kpi["new_week"] == 3  # two active and the closed one; paused and withdrawn do not count
    assert kpi["open_rooms"] == 1

    brk.login(client, buyer)
    html = client.get(MARKET).data.decode()
    assert _kpi(html, "active") == "4" and _kpi(html, "new") == "3" and _kpi(html, "rooms") == "1"
    assert _kpi(html, "notional") == "$3.55M"
    assert "1 of the 4 active deals are samples" in html


def test_kpis_without_priced_deals_say_na(client, brk):
    m = brk.member("buyer")
    brk.listing(brk.member("seller"), price=None, total_value=None)
    brk.login(client, m)
    assert _kpi(client.get(MARKET).data.decode(), "notional") == "n/a"


# --- deal board -------------------------------------------------------------------------------------
def test_deal_board_cells_and_links(app, client, brk):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    brk.listing(seller, region="ERCOT", energy_type="power")
    brk.listing(seller, region="ERCOT", energy_type="power")
    brk.listing(seller, region="PJM", energy_type="recs", quantity_unit="REC")
    brk.listing(seller, region="CAISO", energy_type="carbon", status="paused")  # not active: no row
    board = mkt.deal_board(mkt.active_counts(access.workspace_id()))
    assert [r["value"] for r in board["rows"]] == ["ERCOT", "PJM"]          # REGIONS order, only with deals
    assert [v for v, _ in board["types"]] == ["power", "recs"]               # ENERGY_TYPES order
    assert [[c["n"] for c in r["cells"]] for r in board["rows"]] == [[2, 0], [0, 1]]
    assert board["total"] == 3 and board["totals"] == [2, 1]

    brk.login(client, buyer)
    board_html = _section(client.get(MARKET).data.decode(), "board")
    assert f'href="{_href(app, "brokerage.deals", region="ERCOT", energy_type="power")}"' in board_html
    assert f'href="{_href(app, "brokerage.deals", region="PJM", energy_type="recs")}"' in board_html
    ercot = re.search(r'<tr>\s*<th scope="row"><a href="[^"]*region=ERCOT".*?</tr>', board_html, re.S).group(0)
    assert "energy_type=recs" not in ercot and '<span class="mk-zero">0</span>' in ercot  # empty cell: no link
    assert "CAISO" not in board_html and "Carbon" not in board_html


def test_home_energy_bars_link_to_filtered_deals(app, client, brk):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    for _ in range(3):
        brk.listing(seller, energy_type="power")
    brk.listing(seller, energy_type="recs", quantity_unit="REC")
    bars = mkt.energy_bars(mkt.active_counts(access.workspace_id()))
    assert [(b["value"], b["n"], b["share"], b["width"]) for b in bars] == [("power", 3, 75, 100), ("recs", 1, 25, 33)]
    brk.login(client, buyer)
    html = client.get(HOME).data.decode()
    assert f'href="{_href(app, "brokerage.deals", energy_type="power")}" data-energy="power"' in html
    assert "3 · 75%" in html and 'style="width: 33%"' in html


# --- price bands ----------------------------------------------------------------------------------
def test_price_bands_median_and_na(client, brk):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    for price in (10.0, 2.0, 4.0):
        brk.listing(seller, energy_type="recs", quantity_unit="REC", price=price)
    brk.listing(seller, energy_type="recs", quantity_unit="REC", price=None, total_value=None)
    brk.listing(seller, energy_type="recs", quantity_unit="REC", price=99.0, status="closed")
    brk.listing(seller, energy_type="carbon", quantity_unit="tCO2e", price=38.0)
    bands = {(b["energy"], b["unit"]): b for b in mkt.price_bands(access.workspace_id())}
    recs = bands[("RECs", "REC")]
    assert (recs["n"], recs["low"], recs["median"], recs["high"]) == (3, 2.0, 4.0, 10.0)
    carbon = bands[("Carbon credits", "tCO2e")]
    assert carbon["n"] == 1 and carbon["low"] is None and carbon["median"] is None and carbon["high"] is None

    brk.login(client, buyer)
    prices = _section(client.get(MARKET).data.decode(), "prices")
    recs_row = re.search(r'data-band="RECs\|REC">.*?</tr>', prices, re.S).group(0)
    assert "$2.00" in recs_row and "$4.00" in recs_row and "$10.00" in recs_row
    carbon_row = re.search(r'data-band="Carbon credits\|tCO2e">.*?</tr>', prices, re.S).group(0)
    assert carbon_row.count("n/a") == 3 and "$38.00" not in carbon_row


def test_price_band_median_of_even_count(app, brk):
    seller = brk.member("seller")
    for price in (1.0, 3.0, 5.0, 11.0):
        brk.listing(seller, price=price)
    (band,) = mkt.price_bands(access.workspace_id())
    assert band["median"] == 4.0 and band["n"] == 4


# --- volume by start quarter --------------------------------------------------------------------------
def test_volume_by_start_quarter(client, brk):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    today = dt.date(2027, 2, 10)
    brk.listing(seller, start_date=dt.date(2027, 3, 1), quantity=1000.0)                      # Q1 2027
    brk.listing(seller, start_date=dt.date(2027, 4, 1), quantity=2500.0)                      # Q2 2027
    brk.listing(seller, start_date=dt.date(2027, 6, 1), quantity=50.0, quantity_unit="MW")    # Q2 2027
    brk.listing(seller, start_date=dt.date(2028, 12, 1), quantity=7.0)                        # Q4 2028
    brk.listing(seller, start_date=dt.date(2029, 1, 1), quantity=7.0)                         # after the window
    brk.listing(seller, start_date=dt.date(2026, 12, 1), quantity=7.0)                        # already started
    brk.listing(seller, start_date=dt.date(2027, 5, 1), quantity=7.0, status="paused")        # not active
    quarters = mkt.by_quarter(access.workspace_id(), today)
    assert [q["label"] for q in quarters][:2] == ["Q1 2027", "Q2 2027"] and quarters[-1]["label"] == "Q4 2028"
    assert [q["n"] for q in quarters] == [1, 2, 0, 0, 0, 0, 0, 1]
    assert quarters[1]["amounts"] == ["2,500 MWh", "50 MW"] and quarters[1]["width"] == 100
    assert quarters[0]["width"] == 50 and quarters[2]["width"] == 0

    brk.login(client, buyer)
    volume = _section(client.get(MARKET).data.decode(), "volume")
    assert volume.count("data-quarter=") == 8


# --- pipeline and activity -----------------------------------------------------------------------------
def test_pipeline_counts_rooms_by_stage(client, brk):
    seller, buyer, other = brk.member("seller"), brk.member("buyer"), brk.member("buyer")
    brk.room(brk.listing(seller), buyer)
    brk.room(brk.listing(seller), other)
    brk.room(brk.listing(seller, status="under_contract"), buyer, stage="contract", revealed=True)
    stages = {s["value"]: s["n"] for s in mkt.pipeline(access.workspace_id())}
    assert stages == {"inquiry": 2, "negotiating": 0, "revealed": 0, "contract": 1, "closed": 0, "declined": 0}

    brk.login(client, buyer)
    pipe = _section(client.get(MARKET).data.decode(), "pipeline")
    assert re.search(r'data-stage="inquiry">.*?<span class="mk-bar-num">2</span>', pipe, re.S)
    assert seller.handle not in pipe and buyer.handle not in pipe


def test_activity_never_names_members(client, brk):
    seller = brk.member("seller", name="Zed Quartz", company="Quartz Holdings")
    buyer = brk.member("buyer", name="Yara Flint", company="Flint Works")
    viewer = brk.member("buyer")
    posted = brk.listing(seller, energy_type="recs", region="PJM", quantity=25000.0, quantity_unit="REC",
                         created_at=utcnow() - dt.timedelta(days=3))
    deal = brk.listing(seller, energy_type="power", region="ERCOT", status="under_contract",
                       created_at=utcnow() - dt.timedelta(days=5))
    room = brk.room(deal, buyer, stage="contract", revealed=True)
    closed = brk.listing(seller, status="closed", created_at=utcnow() - dt.timedelta(days=6))
    brk.room(closed, buyer, stage="closed", revealed=True)
    events = mkt.activity(access.workspace_id())
    texts = [e["text"] for e in events]
    assert [e["ref"] for e in events if e["ref"]] == [posted.ref]  # only the active deal is linked
    assert "New RECs deal in PJM: 25,000 REC" in texts
    assert f"{deal.ref} moved to contract" in texts and f"{closed.ref} closed" in texts
    assert texts.count(f"{closed.ref} closed") == 1  # listing and room report the same event once
    assert len(events) <= mkt.ACTIVITY_MAX and room.id

    brk.login(client, viewer)
    html = client.get(MARKET).data.decode()
    act = _section(html, "activity")
    assert f'href="/brokerage/deals/{posted.ref}"' in act
    assert f'href="/brokerage/deals/{deal.ref}"' not in act  # under contract: not open to everyone
    for m in (seller, buyer):
        for secret in (m.display_name, m.company, m.phone_e164, access.format_phone(m.phone_e164)):
            assert secret not in act and secret not in html


def test_activity_keeps_the_latest_ten(app, brk):
    seller = brk.member("seller")
    for i in range(14):
        brk.listing(seller, created_at=utcnow() - dt.timedelta(hours=i))
    events = mkt.activity(access.workspace_id())
    assert len(events) == 10 and events[0]["at"] > events[-1]["at"]


# --- reference prices -------------------------------------------------------------------------------
def test_reference_section_shows_source_as_of_and_link(client, brk):
    m = brk.member("buyer")
    ws_id = m.workspace_id
    _ref(ws_id)
    _ref(ws_id, name="LCFS credit", energy_type="other", value=None, value_text="57 to 98", unit="$/credit",
         url="javascript:alert(1)", confidence="low", sort_order=60, note=None)
    _ref(ws_id, name="Henry Hub Cal-2027 strip", energy_type="natural_gas", value=2.91, unit="$/MMBtu",
         as_of="2026-12-07", source="CME settlement", url=None, confidence="medium", sort_order=40)
    brk.login(client, m)
    refs = _section(client.get(MARKET).data.decode(), "refs")
    assert "Public reference figures with their sources. Not quotes from this brokerage." in refs
    assert ('<a href="https://www.rggi.org/auctions/auction-results" rel="noopener noreferrer" target="_blank">'
            "RGGI Inc. auction results</a>") in refs
    assert "$38.52<small>/short ton CO2</small>" in refs and "As of 2026-12-02" in refs and "Record high" in refs
    assert "57 to 98" in refs and "javascript:" not in refs and "Low confidence" in refs
    assert "$2.91<small>/MMBtu</small>" in refs and "CME settlement" in refs
    # groups follow the sort order of their first figure: carbon (10), gas (40), other (60)
    assert refs.index("<h3>Carbon credits</h3>") < refs.index("<h3>Natural gas</h3>") < refs.index("<h3>Other</h3>")


def test_home_reference_strip_mixes_types_up_to_six(client, brk):
    m = brk.member("buyer")
    for i in range(5):
        _ref(m.workspace_id, name=f"Carbon {i}", sort_order=10 + i)
    _ref(m.workspace_id, name="Gas 1", energy_type="natural_gas", sort_order=40)
    _ref(m.workspace_id, name="Power 1", energy_type="power", sort_order=42)
    _ref(m.workspace_id, name="Power 2", energy_type="power", sort_order=43)
    strip = mkt.reference_strip(mkt.references(m.workspace_id))
    assert [r["ref"].name for r in strip] == ["Carbon 0", "Carbon 1", "Carbon 2", "Carbon 3", "Gas 1", "Power 1"]
    brk.login(client, m)
    html = client.get(HOME).data.decode()
    assert html.count('class="mk-ref"') == 6 and "As of 2026-12-02" in html and "RGGI Inc. auction results" in html
    assert "Not quotes from this brokerage" in html


# --- anonymity and the home page ----------------------------------------------------------------------
def test_home_and_market_never_show_owner_identity(client, brk):
    seller = brk.member("seller", name="Odile Vantablack", company="Vantablack Power")
    broker = brk.member("broker", name="Ignatius Brokerly", company="Brokerly Partners")
    buyer = brk.member("buyer", name="Quinn Viewer")
    for etype in ("power", "recs", "carbon"):
        brk.listing(seller, energy_type=etype)
    brk.listing(broker, energy_type="natural_gas", quantity_unit="MMBtu")
    brk.room(brk.listing(seller), brk.member("buyer", name="Hidden Buyer"), stage="contract", revealed=True)
    brk.login(client, buyer)
    for url in (HOME, MARKET):
        html = client.get(url).data.decode()
        for m in (seller, broker):
            for secret in (m.display_name, m.company, m.phone_e164, access.format_phone(m.phone_e164)):
                assert secret not in html, (url, secret)
        assert "Hidden Buyer" not in html


def test_home_keeps_member_stats_and_actions(client, brk):
    mgr = brk.manager(name="Mia Manager")
    brk.listing(mgr)
    brk.login(client, mgr)
    html = client.get(HOME).data.decode()
    assert "Hi, Mia" in html and f"{mgr.role_label} {mgr.handle}" in html
    assert "Post a deal" in html and "Invite with a QR code" in html and "Market at a glance" in html
    assert 'href="/brokerage/market"' in html and 'data-stat="mine"><b>1</b>' in html
    assert html.index("Market at a glance") < html.index("Post a deal") < html.index("Latest deals")


def test_home_shared_count_only_counts_viewable_unseen_shares(client, brk):
    broker, seller, buyer = brk.member("broker"), brk.member("seller"), brk.member("buyer")

    def share(listing, seen=False):
        db.session.add(Share(workspace_id=listing.workspace_id, listing_id=listing.id, from_id=broker.id,
                             to_member_id=buyer.id, seen_at=utcnow() if seen else None))
        db.session.commit()

    share(brk.listing(seller))                                  # counts: active, not opened
    share(brk.listing(seller), seen=True)                       # opened already
    share(brk.listing(seller, status="paused"))                 # hidden from the buyer now
    share(brk.listing(seller, status="withdrawn"))              # hidden from the buyer now
    in_room = brk.listing(seller, status="under_contract")
    brk.room(in_room, buyer, stage="contract", revealed=True)
    share(in_room)                                              # counts: the buyer is in its room
    brk.login(client, buyer)
    html = client.get(HOME).data.decode()
    assert 'data-stat="shared"><b>2</b>' in html
    shared_page = client.get("/brokerage/shared").data.decode()
    assert shared_page.count("brk-pill ok") == 2                # the Shared page shows the same two as New


def test_deals_list_links_to_the_market(client, brk):
    m = brk.member("buyer")
    brk.login(client, m)
    assert 'href="/brokerage/market"' in client.get("/brokerage/deals").data.decode()


# --- with the sample market loaded -------------------------------------------------------------------
def test_market_and_home_with_the_seed_loaded(client, brk):
    from platform_app.apps.brokerage import seed_data
    member = brk.member("buyer", name="Real Person")
    seed.seed_market()
    db.session.commit()
    brk.login(client, member)
    html = client.get(MARKET).data.decode()
    kpi = mkt.overview(member.workspace_id)
    assert kpi["samples"] == kpi["active"] > 0
    assert f"{kpi['samples']} of the {kpi['active']} active deals are samples" in html
    assert html.count('class="brk-card mk-refcard"') == len(seed_data.INDICATORS)
    activity = _section(html, "activity")
    assert "moved to contract" in activity and " closed<" in activity and "New " in activity
    assert html.count('rel="noopener noreferrer" target="_blank"') == sum(1 for i in seed_data.INDICATORS if i["url"])
    for _key, _role, display, company, phone in seed.MEMBERS:
        assert display not in html and company not in html and access.format_phone(phone) not in html
    home = client.get(HOME).data.decode()
    assert home.count('class="mk-ref"') == mkt.STRIP_MAX and home.count('class="brk-card brk-deal"') == 5
    for _key, _role, display, company, phone in seed.MEMBERS:
        assert display not in home and company not in home and access.format_phone(phone) not in home
