"""Deals slice: browsing active deals with filters, sorting and paging, and the deal page."""
import datetime as dt
import re
from urllib.parse import parse_qs, urlsplit

import pytest

from platform_app.apps.brokerage import access
from platform_app.apps.brokerage.constants import PAGE_SIZE
from platform_app.apps.brokerage.models.listing import Share
from platform_app.core.extensions import db
from platform_app.core.utils import to_local, utcnow

DEAL_REF = re.compile(r'class="brk-deal-ref">(D-[A-Z0-9]{5})<')
INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>")
BASE = dt.datetime(2026, 12, 1, 12, 0)


def refs(html):
    return DEAL_REF.findall(html)


def assert_clean_page(html):
    assert not INLINE_SCRIPT.search(html), "inline script"
    assert not re.search(r"\son[a-z]+=", html), "inline event handler"
    assert "\u2013" not in html and "\u2014" not in html, "en or em dash"


def assert_anonymous(html, member):
    """None of `member`'s private identity is in the page."""
    digits = member.phone_e164[2:]
    assert member.display_name not in html
    assert member.company not in html
    assert member.phone_e164 not in html and digits not in html
    assert access.format_phone(member.phone_e164) not in html
    assert f"{digits[:3]}-{digits[3:6]}-{digits[6:]}" not in html


@pytest.fixture()
def market(brk):
    """Four active deals with different terms, plus one of each other status."""
    seller = brk.member("seller", name="Olivia Ownername", company="Secretco Energy")
    deals = {
        "A": brk.listing(seller, ref="D-AAAA2", energy_type="power", region="ERCOT", quantity=1000.0,
                         start_date=dt.date(2027, 1, 1), term_months=12, price_type="fixed",
                         delivery_point="Houston Hub", created_at=BASE),
        "B": brk.listing(seller, ref="D-BBBB3", energy_type="natural_gas", region="PJM", quantity=50000.0,
                         quantity_unit="MMBtu", start_date=dt.date(2027, 6, 1), term_months=24, price_type="index",
                         delivery_point="Henry Hub", created_at=BASE + dt.timedelta(days=1)),
        "C": brk.listing(seller, ref="D-CCCC4", energy_type="renewable_ppa", region="CAISO", quantity=250000.0,
                         start_date=dt.date(2028, 1, 1), term_months=120, price_type="negotiable", price=None,
                         total_value=None, delivery_point="SP15", created_at=BASE + dt.timedelta(days=2)),
        "D": brk.listing(seller, ref="D-DDDD5", energy_type="power", region="CAISO", quantity=5000.0,
                         start_date=dt.date(2027, 3, 1), term_months=6, price_type="fixed",
                         created_at=BASE + dt.timedelta(days=3)),
    }
    hidden = [brk.listing(seller, ref=f"D-HID{i}2", status=s, region="ERCOT")
              for i, s in enumerate(("paused", "under_contract", "closed", "withdrawn"))]
    return seller, deals, hidden


def browse(client, brk, query=""):
    viewer = brk.member("buyer")
    brk.login(client, viewer)
    r = client.get("/brokerage/deals" + query)
    assert r.status_code == 200
    return r.data.decode()


# --- browse ----------------------------------------------------------------------------------------
def test_browse_shows_only_active_deals_newest_first(client, brk, market):
    seller, deals, hidden = market
    html = browse(client, brk)
    assert refs(html) == ["D-DDDD5", "D-CCCC4", "D-BBBB3", "D-AAAA2"]
    for listing in hidden:
        assert listing.ref not in html
    assert "4 deals · Newest first" in html
    assert '<details class="brk-filters">' in html  # closed when nothing is filtered
    assert_anonymous(html, seller)
    assert_clean_page(html)


def test_browse_signed_out_goes_to_login(client):
    for path in ("/brokerage/deals", "/brokerage/deals/D-AAAA2"):
        r = client.get(path)
        assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"]


def test_browse_empty_market(client, brk):
    html = browse(client, brk)
    assert "No deals yet." in html and "0 deals" in html


@pytest.mark.parametrize("query, want", [
    ("?region=CAISO", {"C", "D"}),
    ("?energy_type=power", {"A", "D"}),
    ("?price_type=fixed", {"A", "D"}),
    ("?price_type=index", {"B"}),
    ("?qmin=5000", {"B", "C", "D"}),
    ("?qmin=5,000", {"B", "C", "D"}),
    ("?qmax=5000", {"A", "D"}),
    ("?qmin=1000&qmax=50000", {"A", "B", "D"}),
    ("?qmin=0.5&qmax=999.99", set()),
    ("?start_from=2027-03-01", {"B", "C", "D"}),
    ("?start_to=2027-03-01", {"A", "D"}),
    ("?start_from=2027-02-01&start_to=2027-12-31", {"B", "D"}),
    ("?term_max=12", {"A", "D"}),
    ("?term_max=120", {"A", "B", "C", "D"}),
    ("?q=d-bbbb", {"B"}),
    ("?q=BBBB3", {"B"}),
    ("?q=hub", {"A", "B"}),
    ("?q=sp15", {"C"}),
    ("?q=%25", set()),
    ("?q=_", set()),
    ("?region=CAISO&energy_type=power", {"D"}),
    ("?region=MARS&energy_type=coal&price_type=barter&sort=sideways", {"A", "B", "C", "D"}),
    ("?region=&energy_type=&qmin=&qmax=&start_from=&start_to=&term_max=&price_type=&q=", {"A", "B", "C", "D"}),
])
def test_filters(client, brk, market, query, want):
    _, deals, _ = market
    html = browse(client, brk, query)
    assert set(refs(html)) == {deals[k].ref for k in want}
    count = len(want)
    assert f"{count} {'deal' if count == 1 else 'deals'} ·" in html


@pytest.mark.parametrize("query, words", [
    ("?qmin=abc", "Min size was ignored"), ("?qmin=nan", "Min size was ignored"),
    ("?qmax=1e400", "Max size was ignored"), ("?qmax=inf", "Max size was ignored"),
    ("?qmin=-5", "Min size was ignored"), ("?qmax=1,5", "Max size was ignored"),
    ("?start_from=2027-13-01", "Start from was ignored"), ("?start_to=tomorrow", "Start by was ignored"),
    ("?term_max=0", "Max term was ignored"), ("?term_max=abc", "Max term was ignored"),
    ("?term_max=1.5", "Max term was ignored"), ("?term_max=361", "Max term was ignored"),
])
def test_bad_filter_values_are_ignored_with_a_small_error(client, brk, market, query, words):
    html = browse(client, brk, query)
    assert len(refs(html)) == 4
    assert words in html and 'class="brk-error"' in html
    assert "<details class=\"brk-filters\" open>" in html  # open so the marked field shows


def test_filter_sheet_chips_and_form_values(client, brk, market):
    html = browse(client, brk, "?region=CAISO&qmin=5000&start_from=2027-02-01&term_max=24&q=sp")
    assert '<details class="brk-filters" open>' in html
    for chip in ("California (CAISO)", "At least 5,000", "Starts from Feb 1, 2027", "Up to 24 months", '"sp"'):
        assert f'<span class="brk-pill ">{chip}' in html.replace("&#34;", '"'), chip
    assert '<option value="CAISO" selected>' in html and 'name="qmin" value="5000"' in html
    assert 'name="start_from" value="2027-02-01"' in html and 'name="q" value="sp"' in html
    assert 'href="/brokerage/deals">Clear</a>' in html and "Show deals" in html


def test_sort_alone_keeps_the_sheet_closed(client, brk, market):
    html = browse(client, brk, "?sort=big")
    assert '<details class="brk-filters">' in html and "Largest first" in html


def test_no_match_has_clear_action(client, brk, market):
    html = browse(client, brk, "?region=CANADA")
    assert "No deals match these filters." in html and "Clear filters" in html and refs(html) == []


def test_search_is_capped_and_escaped(client, brk, market):
    html = browse(client, brk, "?q=%3Cb%3E" + "x" * 60)
    assert "<b>xxx" not in html
    shown = re.search(r'name="q" value="([^"]*)"', html).group(1)
    assert shown == "&lt;b&gt;" + "x" * 37


@pytest.mark.parametrize("sort, order", [
    ("new", "DCBA"), ("", "DCBA"), ("bogus", "DCBA"), ("start", "ADBC"), ("big", "CBDA"), ("small", "ADBC"),
])
def test_sorts(client, brk, market, sort, order):
    _, deals, _ = market
    html = browse(client, brk, f"?sort={sort}")
    assert refs(html) == [deals[k].ref for k in order]


def test_sort_ties_break_on_newest_id(client, brk):
    seller = brk.member("seller")
    first = brk.listing(seller, quantity=10.0, start_date=dt.date(2027, 1, 1), created_at=BASE)
    second = brk.listing(seller, quantity=10.0, start_date=dt.date(2027, 1, 1), created_at=BASE)
    for sort in ("new", "start", "big", "small"):
        brk.logout(client)
        assert refs(browse(client, brk, f"?sort={sort}")) == [second.ref, first.ref]


def test_paging_keeps_filters(client, brk):
    seller = brk.member("seller")
    made = [brk.listing(seller, quantity=float(i + 1), region="ERCOT", created_at=BASE + dt.timedelta(hours=i))
            for i in range(PAGE_SIZE + 5)]
    brk.listing(seller, region="PJM")
    html = browse(client, brk, "?region=ERCOT&sort=big")
    assert len(refs(html)) == PAGE_SIZE and refs(html)[0] == made[-1].ref
    assert "25 deals" in html and "Page 1 of 2" in html and 'rel="prev"' not in html
    next_url = re.search(r'href="([^"]+)" rel="next"', html).group(1).replace("&amp;", "&")
    assert parse_qs(urlsplit(next_url).query) == {"region": ["ERCOT"], "sort": ["big"], "page": ["2"]}
    page2 = client.get(next_url).data.decode()
    assert refs(page2) == [m.ref for m in made[:5]][::-1]
    assert "Page 2 of 2" in page2 and 'rel="next"' not in page2
    prev_url = re.search(r'href="([^"]+)" rel="prev"', page2).group(1).replace("&amp;", "&")
    assert parse_qs(urlsplit(prev_url).query) == {"region": ["ERCOT"], "sort": ["big"]}


@pytest.mark.parametrize("page, shown", [("abc", 1), ("0", 1), ("-2", 1), ("1.5", 1), ("2", 2), ("99", 2)])
def test_bad_or_large_page_numbers(client, brk, page, shown):
    seller = brk.member("seller")
    for _ in range(PAGE_SIZE + 1):
        brk.listing(seller)
    html = browse(client, brk, f"?page={page}")
    assert f"Page {shown} of 2" in html
    assert len(refs(html)) == (PAGE_SIZE if shown == 1 else 1)


def test_one_page_has_no_pager(client, brk, market):
    assert "Page 1 of" not in browse(client, brk)


def test_list_cards_show_sample_pill(client, brk):
    seller = brk.member("seller")
    brk.listing(seller, is_sample=True)
    assert ">Sample<" in browse(client, brk)


# --- deal page --------------------------------------------------------------------------------------
def deal_html(client, member, listing, status=200):
    r = client.get(f"/brokerage/deals/{listing.ref}")
    assert r.status_code == status
    return r.data.decode()


def test_deal_page_shows_terms_and_stays_anonymous(client, brk):
    seller = brk.member("seller", name="Olivia Ownername", company="Secretco Energy")
    listing = brk.listing(seller, state="TX", delivery_point="Houston Hub", quantity=50000.0, shape="baseload",
                          start_date=dt.date(2027, 1, 1), term_months=24, price=42.0, price_type="fixed",
                          total_value=2100000.0, details="Line one\nLine <two>", is_sample=True)
    buyer = brk.member("buyer")
    brk.login(client, buyer)
    html = deal_html(client, buyer, listing)
    posted = to_local(listing.created_at)
    for text in ("Electricity", "Texas (ERCOT), TX", "Houston Hub", "50,000 MWh", "Baseload (7x24)", "Jan 2027",
                 "24 months, ends Dec 2028", "$42.00 per MWh", "Fixed price", "$2.10M", ">Active<", ">Sample<",
                 f"Posted by <strong>{seller.public_label}</strong>", "Line one<br>Line &lt;two&gt;",
                 f"Posted</dt><dd>{posted:%b} {posted.day}, {posted.year}</dd>"):
        assert text in html, text
    assert_anonymous(html, seller)
    assert_clean_page(html)


def test_deal_page_skips_blank_optional_terms(client, brk):
    seller = brk.member("seller")
    listing = brk.listing(seller, price=None, total_value=None, price_type="negotiable", term_months=1,
                          start_date=dt.date(2027, 2, 1))
    buyer = brk.member("buyer")
    brk.login(client, buyer)
    html = deal_html(client, buyer, listing)
    assert "Negotiable" in html and "1 month, ends Feb 2027" in html
    for label in ("Price</dt>", "Total value", "Delivery point", "Shape", "Details", ">Sample<"):
        assert label not in html, label


def test_deal_page_lowercase_ref_and_unknown_ref(client, brk):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    listing = brk.listing(seller)
    brk.login(client, buyer)
    assert client.get(f"/brokerage/deals/{listing.ref.lower()}").status_code == 200
    assert client.get("/brokerage/deals/D-NOPE2").status_code == 404


@pytest.mark.parametrize("status", ["paused", "under_contract", "closed", "withdrawn"])
def test_non_active_deal_is_404_for_strangers_but_open_to_owner_parties_and_managers(client, brk, status):
    seller = brk.member("seller", name="Olivia Ownername", company="Secretco Energy")
    buyer, broker, stranger = brk.member("buyer"), brk.member("broker"), brk.member("buyer")
    mgr = brk.manager()
    listing = brk.listing(seller, status=status)
    room = brk.room(listing, buyer, broker=broker)
    brk.login(client, stranger)
    deal_html(client, stranger, listing, status=404)
    for who in (seller, buyer, broker, mgr):
        brk.logout(client)
        brk.login(client, who)
        html = deal_html(client, who, listing)
        assert "I'm interested" not in html and "Share with contacts" not in html
        if who is not seller:
            assert_anonymous(html, seller)
    brk.logout(client)
    brk.login(client, buyer)
    assert f'href="/brokerage/rooms/{room.id}">Open deal room<' in deal_html(client, buyer, listing)


@pytest.mark.parametrize("role, manager, share", [("buyer", False, False), ("broker", False, True),
                                                  ("buyer", True, True), ("seller", True, True)])
def test_interest_button_for_buyers_brokers_and_managers(client, brk, role, manager, share):
    seller = brk.member("seller", name="Olivia Ownername", company="Secretco Energy")
    listing = brk.listing(seller)
    viewer = brk.member(role, manager=manager)
    brk.login(client, viewer)
    html = deal_html(client, viewer, listing)
    assert f'action="/brokerage/deals/{listing.ref}/interest"' in html and "I'm interested" in html
    assert f"The seller sees you as {viewer.public_label}. You choose when to share who you are." in html
    assert "Open deal room" not in html
    assert ("Edit deal" in html) is manager
    assert (f'href="/brokerage/deals/{listing.ref}/share"' in html) is share
    assert ("Manage this deal" in html) is manager
    assert_anonymous(html, seller)


def test_seller_viewing_someone_elses_deal_gets_no_interest_button(client, brk):
    seller, other = brk.member("seller"), brk.member("seller")
    listing = brk.listing(seller)
    brk.login(client, other)
    html = deal_html(client, other, listing)
    assert "I'm interested" not in html and "/interest" not in html and "/share" not in html
    assert "Only buyers and brokers can ask about a deal." in html
    assert "Edit deal" not in html and "/status" not in html


def test_existing_room_shows_open_room_instead_of_interest(client, brk):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    listing = brk.listing(seller)
    room = brk.room(listing, buyer)
    brk.login(client, buyer)
    html = deal_html(client, buyer, listing)
    assert f'href="/brokerage/rooms/{room.id}">Open deal room<' in html
    assert "I'm interested" not in html


def test_broker_who_brought_a_buyer_sees_that_room_and_can_still_ask(client, brk):
    seller, buyer, broker = brk.member("seller"), brk.member("buyer"), brk.member("broker")
    listing = brk.listing(seller)
    room = brk.room(listing, buyer, broker=broker)
    brk.login(client, broker)
    html = deal_html(client, broker, listing)
    assert f'href="/brokerage/rooms/{room.id}">Open your client' in html
    assert "I'm interested" in html


def test_owner_sees_edit_status_and_interest_count(client, brk):
    seller = brk.member("seller", name="Olivia Ownername")
    listing = brk.listing(seller)
    brk.room(listing, brk.member("buyer"))
    brk.room(listing, brk.member("buyer"))
    brk.room(brk.listing(seller), brk.member("buyer"))  # another deal's room is not counted
    brk.login(client, seller)
    html = deal_html(client, seller, listing)
    assert f'href="/brokerage/sell/{listing.ref}/edit"' in html
    assert f'action="/brokerage/sell/{listing.ref}/status"' in html and '<option value="active" selected>' in html
    assert 'href="/brokerage/inbox">2 interested<' in html
    assert f"Posted by you. Others see <strong>{seller.public_label}</strong>." in html
    assert "I'm interested" not in html and "/share" not in html and "Manage this deal" not in html


def test_broker_owner_can_share_own_active_deal(client, brk):
    broker = brk.member("broker")
    listing = brk.listing(broker)
    brk.login(client, broker)
    html = deal_html(client, broker, listing)
    assert f'href="/brokerage/deals/{listing.ref}/share"' in html and "Edit deal" in html


def test_manager_sees_count_but_no_inbox_link_for_others_deal(client, brk):
    seller = brk.member("seller")
    listing = brk.listing(seller)
    brk.room(listing, brk.member("buyer"))
    mgr = brk.manager()
    brk.login(client, mgr)
    html = deal_html(client, mgr, listing)
    assert "1 interested." in html and 'href="/brokerage/inbox">1 interested' not in html
    assert f'href="/brokerage/sell/{listing.ref}/edit"' in html


def test_opening_a_shared_deal_marks_my_shares_seen(client, brk):
    seller, broker = brk.member("seller"), brk.member("broker")
    buyer, other = brk.member("buyer"), brk.member("buyer")
    listing, elsewhere = brk.listing(seller), brk.listing(seller)
    mine = [Share(workspace_id=listing.workspace_id, listing_id=listing.id, from_id=broker.id, to_member_id=buyer.id)
            for _ in range(2)]
    theirs = Share(workspace_id=listing.workspace_id, listing_id=listing.id, from_id=broker.id, to_member_id=other.id)
    other_deal = Share(workspace_id=listing.workspace_id, listing_id=elsewhere.id, from_id=broker.id,
                       to_member_id=buyer.id)
    db.session.add_all(mine + [theirs, other_deal])
    db.session.commit()
    brk.login(client, buyer)
    before = utcnow()
    deal_html(client, buyer, listing)
    for share in mine + [theirs, other_deal]:
        db.session.refresh(share)
    assert all(s.seen_at is not None and s.seen_at >= before.replace(microsecond=0) for s in mine)
    assert theirs.seen_at is None and other_deal.seen_at is None
    first_seen = mine[0].seen_at
    deal_html(client, buyer, listing)
    db.session.refresh(mine[0])
    assert mine[0].seen_at == first_seen


def test_shared_deal_that_is_no_longer_active_stays_hidden_and_unseen(client, brk):
    seller, broker, buyer = brk.member("seller"), brk.member("broker"), brk.member("buyer")
    listing = brk.listing(seller, status="paused")
    share = Share(workspace_id=listing.workspace_id, listing_id=listing.id, from_id=broker.id, to_member_id=buyer.id)
    db.session.add(share)
    db.session.commit()
    brk.login(client, buyer)
    deal_html(client, buyer, listing, status=404)
    db.session.refresh(share)
    assert share.seen_at is None


def test_deal_text_is_escaped(client, brk):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    listing = brk.listing(seller, delivery_point="<img src=x>", details="<script>alert(1)</script>")
    brk.login(client, buyer)
    html = deal_html(client, buyer, listing)
    assert "<img src=x>" not in html and "<script>alert" not in html
    assert "&lt;img src=x&gt;" in html and "&lt;script&gt;" in html


def test_posted_date_is_local_time(client, brk):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    listing = brk.listing(seller, created_at=dt.datetime(2027, 1, 1, 3, 0))  # 03:00 UTC is Dec 31 in California
    brk.login(client, buyer)
    assert "Posted</dt><dd>Dec 31, 2026</dd>" in deal_html(client, buyer, listing)
