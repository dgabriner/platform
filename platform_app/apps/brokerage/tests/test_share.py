"""Share slice: a broker shares a deal with contacts (members get a notification and a "Shared
with me" row; anyone else gets a single-use join link to text), and "Shared with me".

The listing owner is anonymous everywhere here: their name, phone and company never show."""
import datetime as dt
import re
from urllib.parse import unquote

import pytest

from platform_app.apps.brokerage import access, services
from platform_app.apps.brokerage.models.contact import Contact
from platform_app.apps.brokerage.models.listing import Share
from platform_app.apps.brokerage.models.member import BrkInvite
from platform_app.core.extensions import db
from platform_app.core.models.alert import Notification
from platform_app.core.utils import utcnow

SHARED = "/brokerage/shared"
OWNER_NAME, OWNER_COMPANY = "Zelda Sellerton", "Hidden Power LLC"


def share_url(listing):
    return f"/brokerage/deals/{listing.ref}/share"


def add(owner, phone, name="Casey Contact"):
    c = Contact(workspace_id=owner.workspace_id, owner_id=owner.id, name=name, phone_e164=phone)
    db.session.add(c)
    db.session.commit()
    return c


def count(model, **where):
    stmt = db.select(db.func.count()).select_from(model)
    for k, v in where.items():
        stmt = stmt.where(getattr(model, k) == v)
    return db.session.execute(stmt).scalar()


def setup_deal(brk, **listing_kw):
    seller = brk.member("seller", name=OWNER_NAME, company=OWNER_COMPANY)
    listing = brk.listing(seller, **listing_kw)
    broker = brk.member("broker", name="Bea Broker")
    return seller, listing, broker


def assert_owner_hidden(html, owner):
    digits = owner.phone_e164[2:]
    for secret in (owner.display_name, owner.company, owner.phone_e164, digits, access.format_phone(owner.phone_e164),
                   f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"):
        assert secret not in html, secret


def html_of(r):
    return r.data.decode()


# --- access control ------------------------------------------------------------------------------
def test_signed_out_goes_to_brokerage_login(client, brk):
    _, listing, _ = setup_deal(brk)
    for method, url in [("get", share_url(listing)), ("post", share_url(listing)), ("get", SHARED)]:
        r = getattr(client, method)(url)
        assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"], url


@pytest.mark.parametrize("role", ["buyer", "seller"])
def test_buyers_and_sellers_cannot_share_but_see_shared(client, brk, role):
    _, listing, broker = setup_deal(brk)
    me = brk.member(role)
    c = add(broker, brk.phone())
    brk.login(client, me)
    assert client.get(share_url(listing)).status_code == 403
    assert client.post(share_url(listing), data={"contact_ids": [c.id]}).status_code == 403
    assert client.get(SHARED).status_code == 200
    assert count(Share) == 0 and count(BrkInvite) == 0


def test_manager_can_share(client, brk):
    _, listing, _ = setup_deal(brk)
    mgr = brk.manager(role="seller", name="Max Manager")
    c = add(mgr, brk.phone(), name="Prospect")
    brk.login(client, mgr)
    assert client.get(share_url(listing)).status_code == 200
    r = client.post(share_url(listing), data={"contact_ids": [c.id]})
    assert r.status_code == 200 and count(Share, from_id=mgr.id) == 1


@pytest.mark.parametrize("status", ["paused", "under_contract", "closed", "withdrawn"])
def test_inactive_listing_is_404(client, brk, status):
    _, listing, broker = setup_deal(brk, status=status)
    c = add(broker, brk.phone())
    brk.login(client, broker)
    assert client.get(share_url(listing)).status_code == 404
    assert client.post(share_url(listing), data={"contact_ids": [c.id]}).status_code == 404
    assert count(Share) == 0 and count(BrkInvite) == 0


def test_unknown_ref_is_404_and_ref_is_case_insensitive(client, brk):
    _, listing, broker = setup_deal(brk)
    brk.login(client, broker)
    assert client.get("/brokerage/deals/D-NOPE1/share").status_code == 404
    assert client.get(f"/brokerage/deals/{listing.ref.lower()}/share").status_code == 200


# --- the share page ------------------------------------------------------------------------------
def test_share_page_lists_only_own_contacts_and_hides_the_owner(client, brk):
    seller, listing, broker = setup_deal(brk)
    member = brk.member("buyer", name="Real Buyer Name", company="Buyer Secret Co")
    a = add(broker, member.phone_e164, name="Alice Friend")
    b = add(broker, brk.phone(), name="bob Prospect")
    other_broker = brk.member("broker")
    z = add(other_broker, brk.phone(), name="Zed Secret")
    brk.login(client, broker)
    r = client.get(share_url(listing))
    html = html_of(r)
    assert r.status_code == 200 and listing.ref in html and 'name="csrf_token"' in html
    assert f'name="contact_ids" value="{a.id}"' in html and f'name="contact_ids" value="{b.id}"' in html
    assert f'value="{z.id}"' not in html and "Zed Secret" not in html
    assert html.index("Alice Friend") < html.index("bob Prospect")
    assert html.count('<span class="brk-pill ok">Member</span>') == 1
    assert "Real Buyer Name" not in html and "Buyer Secret Co" not in html
    assert f'href="/brokerage/contacts/new?next=/brokerage/deals/{listing.ref}/share"' in html
    assert 'name="note"' in html and f'maxlength="{500}"' in html
    assert_owner_hidden(html, seller)


def test_share_page_without_contacts(client, brk):
    _, listing, broker = setup_deal(brk)
    brk.login(client, broker)
    html = html_of(client.get(share_url(listing)))
    assert "Add a contact first" in html and 'name="contact_ids"' not in html


def test_share_page_marks_contacts_already_sent(client, brk):
    _, listing, broker = setup_deal(brk)
    c = add(broker, brk.member("buyer").phone_e164, name="Sent Sam")
    brk.login(client, broker)
    client.post(share_url(listing), data={"contact_ids": [c.id]})
    html = html_of(client.get(share_url(listing)))
    assert "Sent before" in html


# --- sharing with a member -----------------------------------------------------------------------
def test_share_with_a_member(client, brk):
    seller, listing, broker = setup_deal(brk)
    buyer = brk.member("buyer", name="Robin Buyer")
    c = add(broker, buyer.phone_e164, name="Robin")
    brk.login(client, broker)
    r = client.post(share_url(listing), data={"contact_ids": [str(c.id)], "note": "  Good fit for your Q1 load  "})
    html = html_of(r)
    assert r.status_code == 200
    assert r.headers["Cache-Control"] == "no-store" and r.headers["Referrer-Policy"] == "no-referrer"
    assert "Sent in the app" in html and "Robin" in html
    assert_owner_hidden(html, seller)
    [s] = db.session.execute(db.select(Share)).scalars().all()
    assert (s.listing_id, s.from_id, s.contact_id, s.to_member_id, s.invite_id, s.note, s.seen_at) == (
        listing.id, broker.id, c.id, buyer.id, None, "Good fit for your Q1 load", None)
    assert s.workspace_id == access.workspace_id()
    [n] = db.session.execute(db.select(Notification)).scalars().all()
    assert (n.user_id, n.workspace_id, n.kind) == (buyer.user_id, buyer.workspace_id, "brokerage")
    assert n.title == "Bea Broker shared a deal with you"
    assert n.body == "Electricity 1,000 MWh in Texas (ERCOT)"
    assert n.url == f"/brokerage/deals/{listing.ref}"
    assert count(BrkInvite) == 0

    brk.logout(client)
    brk.login(client, buyer)
    html = html_of(client.get(SHARED))
    assert "Bea Broker" in html and "Good fit for your Q1 load" in html and listing.ref in html
    assert '<span class="brk-pill ok">New</span>' in html
    assert f'href="/brokerage/deals/{listing.ref}"' in html
    assert_owner_hidden(html, seller)
    db.session.expire_all()
    assert db.session.get(Share, s.id).seen_at is None  # the deal page marks it seen, not this list


def test_share_with_a_member_twice_reports_already(client, brk):
    _, listing, broker = setup_deal(brk)
    buyer = brk.member("buyer")
    c = add(broker, buyer.phone_e164, name="Twice Tom")
    brk.login(client, broker)
    assert "Sent in the app" in html_of(client.post(share_url(listing), data={"contact_ids": [c.id]}))
    html = html_of(client.post(share_url(listing), data={"contact_ids": [c.id]}))
    assert "Already has this deal" in html and "Sent in the app" not in html
    brk.logout(client)
    other = brk.member("broker")
    c2 = add(other, buyer.phone_e164, name="Tom Again")
    brk.login(client, other)
    assert "Already has this deal" in html_of(client.post(share_url(listing), data={"contact_ids": [c2.id]}))
    assert count(Share) == 1 and count(Notification) == 1


# --- sharing with someone who is not a member ----------------------------------------------------
def _token_from(html):
    urls = re.findall(r'value="(http[^"]+/brokerage/join/[^"]+)"', html)
    assert len(urls) == 1, urls
    return urls[0], urls[0].rsplit("/", 1)[1]


def test_share_with_a_non_member_makes_a_single_use_invite(client, brk):
    seller, listing, broker = setup_deal(brk)
    c = add(broker, "+14155550142", name="Nina Newcomer")
    brk.login(client, broker)
    r = client.post(share_url(listing), data={"contact_ids": [c.id], "note": "Worth a look"})
    html = html_of(r)
    assert r.status_code == 200
    assert r.headers["Cache-Control"] == "no-store" and r.headers["Referrer-Policy"] == "no-referrer"
    assert "Not a member yet" in html and "Text Nina the link" in html
    [inv] = db.session.execute(db.select(BrkInvite)).scalars().all()
    assert (inv.kind, inv.role, inv.max_uses, inv.uses, inv.listing_id, inv.created_by_id) == (
        "join", "buyer", 1, 0, listing.id, broker.id)
    # test-change (security review, finding 14): share links carry no contact name
    assert inv.label == f"Share {listing.ref}" and "Nina" not in inv.label and inv.revoked_at is None
    assert abs((inv.expires_at - utcnow()) - dt.timedelta(days=14)) < dt.timedelta(minutes=5)
    [s] = db.session.execute(db.select(Share)).scalars().all()
    assert (s.contact_id, s.invite_id, s.to_member_id, s.note) == (c.id, inv.id, None, "Worth a look")
    assert count(Notification) == 0

    url, token = _token_from(html)
    assert url == f"http://localhost/brokerage/join/{token}"
    assert services.find_invite(token) is inv
    assert inv.token_hash == access.token_hash(token) and token not in (inv.token_hash, inv.token_prefix)
    sms = re.search(r'href="(sms:\+14155550142\?&amp;body=[^"]+)"', html).group(1)
    body = unquote(sms.split("body=", 1)[1])
    # test-change (cp4, approved T2): outbound texts use the brand name, by default Counterparty
    assert body == f"Bea shared an energy deal with you on Counterparty: {url}\nWorth a look"
    assert 'data-copy="#share-link-1"' in html and 'id="share-link-1"' in html
    assert f'data-share-url="{url}"' in html
    assert_owner_hidden(html, seller)
    # The raw token is shown once: the share page itself never shows it again.
    assert token not in html_of(client.get(share_url(listing)))


def test_share_link_uses_the_public_url_when_set(app, client, brk):
    app.config["BROKERAGE_PUBLIC_URL"] = "https://deals.example.test/"
    _, listing, broker = setup_deal(brk)
    c = add(broker, brk.phone(), name="Pub Lic")
    brk.login(client, broker)
    url, token = _token_from(html_of(client.post(share_url(listing), data={"contact_ids": [c.id]})))
    assert url == f"https://deals.example.test/brokerage/join/{token}"


def test_sms_text_without_note(client, brk):
    _, listing, broker = setup_deal(brk)
    c = add(broker, "+14155550142", name="No Note")
    brk.login(client, broker)
    html = html_of(client.post(share_url(listing), data={"contact_ids": [c.id]}))
    url, _ = _token_from(html)
    sms = re.search(r'href="sms:\+14155550142\?&amp;body=([^"]+)"', html).group(1)
    # test-change (cp4, approved T2): outbound texts use the brand name, by default Counterparty
    assert unquote(sms) == f"Bea shared an energy deal with you on Counterparty: {url}"
    s = db.session.execute(db.select(Share)).scalar()
    assert s.note is None


def test_sms_text_uses_the_configured_brand_name(app, client, brk):
    app.config["BROKERAGE_BRAND_NAME"] = "Basis"
    _, listing, broker = setup_deal(brk)
    c = add(broker, "+14155550142", name="Brand Check")
    brk.login(client, broker)
    html = html_of(client.post(share_url(listing), data={"contact_ids": [c.id]}))
    url, _ = _token_from(html)
    sms = re.search(r'href="sms:\+14155550142\?&amp;body=([^"]+)"', html).group(1)
    assert unquote(sms) == f"Bea shared an energy deal with you on Basis: {url}"
    assert "Counterparty" not in unquote(sms) and "Anonymous Brokerage" not in html


# --- skips ---------------------------------------------------------------------------------------
def test_skips_self_owner_and_paused_members(client, brk):
    seller, listing, broker = setup_deal(brk)
    paused = brk.member("buyer", status="disabled", name="Paused Person")
    me = add(broker, broker.phone_e164, name="Me Myself")
    owner = add(broker, seller.phone_e164, name="Owner Alias")
    gone = add(broker, paused.phone_e164, name="Paused Pal")
    brk.login(client, broker)
    html = html_of(client.post(share_url(listing), data={"contact_ids": [me.id, owner.id, gone.id]}))

    def outcome(name):
        return html.split(name, 1)[1].split("</li>", 1)[0]
    assert "That&#39;s you" in outcome("Me Myself")
    # test-change (security review, finding 9): the owner and a paused account read exactly like a
    # delivered share, so the result never tells which contact posted the deal or is paused
    assert "Sent in the app" in outcome("Owner Alias") and "Sent in the app" in outcome("Paused Pal")
    assert "Already has this deal" not in html and "Account paused" not in html
    assert "posted" not in html.lower()
    assert "Paused Person" not in html
    # test-change (cp4, D1): the owner and the paused account now get a stored share that is never
    # delivered, so a second share and the share page read exactly as for any member
    assert count(Share) == 2 and count(Notification) == 0 and count(BrkInvite) == 0
    assert {s.to_member_id for s in db.session.execute(db.select(Share)).scalars()} == {seller.id, paused.id}
    assert OWNER_NAME not in html and OWNER_COMPANY not in html


def _pills(html, name):
    """The pill texts on the row of contact `name` (share page or share result)."""
    row = html.split(f"<strong>{name}</strong>", 1)[1].split("</li>", 1)[0]
    return re.findall(r'<span class="brk-pill [a-z]+">([^<]+)</span>', row)


def test_a_broker_cannot_tell_the_owner_from_any_member(client, brk):
    seller, listing, broker = setup_deal(brk)
    buyer = brk.member("buyer")
    owner_c = add(broker, seller.phone_e164, name="Owner Alias")
    member_c = add(broker, buyer.phone_e164, name="Member Alias")
    both = {"contact_ids": [owner_c.id, member_c.id]}
    brk.login(client, broker)

    def same(html, expected):
        assert _pills(html, "Owner Alias") == _pills(html, "Member Alias") == expected
        assert "posted" not in html.lower() and OWNER_NAME not in html and OWNER_COMPANY not in html

    same(html_of(client.get(share_url(listing))), ["Member"])
    same(html_of(client.post(share_url(listing), data=both)), ["Sent in the app"])
    same(html_of(client.get(share_url(listing))), ["Member", "Sent before"])
    same(html_of(client.post(share_url(listing), data=both)), ["Already has this deal"])
    brk.logout(client)

    other = brk.member("broker")
    add(other, seller.phone_e164, name="Owner Alias")
    add(other, buyer.phone_e164, name="Member Alias")
    brk.login(client, other)
    same(html_of(client.get(share_url(listing))), ["Member"])
    ids = [c.id for c in db.session.execute(db.select(Contact).filter_by(owner_id=other.id)).scalars()]
    same(html_of(client.post(share_url(listing), data={"contact_ids": ids})), ["Already has this deal"])

    # Stored like any share, but only the real member is told.
    assert count(Share, to_member_id=seller.id) == 1 and count(Share, to_member_id=buyer.id) == 1
    assert [n.user_id for n in db.session.execute(db.select(Notification)).scalars()] == [buyer.user_id]
    brk.logout(client)

    # The owner never sees a share of their own deal.
    brk.login(client, seller)
    html = html_of(client.get(SHARED))
    assert listing.ref not in html and "Nothing shared with you yet." in html
    assert 'data-stat="shared"><b>0</b>' in html_of(client.get("/brokerage/"))


def test_a_paused_account_reads_like_a_member_and_is_not_told(client, brk):
    _, listing, broker = setup_deal(brk)
    paused = brk.member("buyer", status="disabled")
    c = add(broker, paused.phone_e164, name="Paused Pal")
    brk.login(client, broker)
    assert _pills(html_of(client.post(share_url(listing), data={"contact_ids": [c.id]})), "Paused Pal") == [
        "Sent in the app"]
    assert "Sent before" in _pills(html_of(client.get(share_url(listing))), "Paused Pal")
    assert _pills(html_of(client.post(share_url(listing), data={"contact_ids": [c.id]})), "Paused Pal") == [
        "Already has this deal"]
    assert count(Share, to_member_id=paused.id) == 1 and count(Notification) == 0 and count(BrkInvite) == 0


def test_broker_can_share_their_own_listing(client, brk):
    broker = brk.member("broker", name="Bea Broker")
    listing = brk.listing(broker)
    buyer = brk.member("buyer")
    c = add(broker, buyer.phone_e164, name="Buyer Friend")
    brk.login(client, broker)
    assert "Sent in the app" in html_of(client.post(share_url(listing), data={"contact_ids": [c.id]}))
    assert count(Share, to_member_id=buyer.id) == 1


# --- picking contacts and the note ---------------------------------------------------------------
def test_foreign_and_bad_contact_ids_are_ignored(client, brk):
    _, listing, broker = setup_deal(brk)
    mine = add(broker, brk.member("buyer").phone_e164, name="Mine Only")
    other = brk.member("broker")
    victim = brk.member("buyer")
    theirs = add(other, victim.phone_e164, name="Their Contact")
    brk.login(client, broker)
    r = client.post(share_url(listing), data={"contact_ids": [mine.id, theirs.id, "abc", "", "999999", "-1", "0",
                                                              str(2**31), "99999999999999999999", "1e3"]})
    html = html_of(r)
    assert r.status_code == 200 and "Mine Only" in html and "Their Contact" not in html
    assert count(Share, to_member_id=victim.id) == 0 and count(Share) == 1
    r = client.post(share_url(listing), data={"contact_ids": [theirs.id]})
    assert r.status_code == 400 and "Pick at least one contact." in html_of(r)
    assert count(Share) == 1


def test_share_needs_a_contact_and_keeps_the_note(client, brk):
    _, listing, broker = setup_deal(brk)
    add(broker, brk.phone(), name="Someone")
    brk.login(client, broker)
    r = client.post(share_url(listing), data={"note": "Take a look"})
    html = html_of(r)
    assert r.status_code == 400 and "Pick at least one contact." in html and ">Take a look</textarea>" in html
    assert count(Share) == 0 and count(BrkInvite) == 0


@pytest.mark.parametrize("note, error", [
    ("n" * 501, "under 500 characters"),
    ("Call me on 415-555-0199", "Keep phone numbers and email addresses out"),
    ("Mail me at someone@example.com", "Keep phone numbers and email addresses out"),
])
def test_note_rules(client, brk, note, error):
    _, listing, broker = setup_deal(brk)
    c = add(broker, brk.phone())
    brk.login(client, broker)
    r = client.post(share_url(listing), data={"contact_ids": [c.id], "note": note})
    html = html_of(r)
    assert r.status_code == 400 and error in html
    assert f'value="{c.id}" checked' in html  # the choice is kept
    assert count(Share) == 0 and count(BrkInvite) == 0


def test_mixed_share_in_one_go(client, brk):
    _, listing, broker = setup_deal(brk)
    member = brk.member("buyer")
    a = add(broker, member.phone_e164, name="Alpha Member")
    b = add(broker, brk.phone(), name="Beta Newcomer")
    c = add(broker, brk.phone(), name="Gamma Newcomer")
    brk.login(client, broker)
    html = html_of(client.post(share_url(listing), data={"contact_ids": [c.id, a.id, b.id]}))
    assert html.index("Alpha Member") < html.index("Beta Newcomer") < html.index("Gamma Newcomer")
    assert html.count("Sent in the app") == 1 and html.count("Not a member yet") == 2
    assert 'id="share-link-2"' in html and 'id="share-link-3"' in html
    assert count(Share) == 3 and count(BrkInvite) == 2 and count(Notification) == 1
    tokens = re.findall(r"/brokerage/join/([A-Za-z0-9_\-]+)\"", html)
    assert len(set(tokens)) == 2 and all(services.find_invite(t) is not None for t in tokens)


# --- shared with me ------------------------------------------------------------------------------
def _share(listing, sender, to, note=None, seen=False, when=None):
    s = Share(workspace_id=listing.workspace_id, listing_id=listing.id, from_id=sender.id, to_member_id=to.id,
              note=note, seen_at=utcnow() if seen else None, created_at=when or utcnow())
    db.session.add(s)
    db.session.commit()
    return s


def test_shared_list_newest_first_with_sender_note_and_new_pill(client, brk):
    seller, old_listing, broker = setup_deal(brk)
    new_listing = brk.listing(seller, energy_type="natural_gas", quantity=5000.0, quantity_unit="MMBtu")
    buyer = brk.member("buyer")
    now = utcnow()
    _share(old_listing, broker, buyer, note="Older <b>note</b>", seen=True, when=now - dt.timedelta(days=2))
    _share(new_listing, broker, buyer, note="Newer note", when=now)
    brk.login(client, buyer)
    html = html_of(client.get(SHARED))
    assert html.index(new_listing.ref) < html.index(old_listing.ref)
    assert html.count("From <strong>Bea Broker</strong>") == 2
    assert "Newer note" in html and "Older &lt;b&gt;note&lt;/b&gt;" in html
    assert html.count('<span class="brk-pill ok">New</span>') == 1
    assert html.index('<span class="brk-pill ok">New</span>') < html.index(old_listing.ref)
    assert "Natural gas" in html and "5,000" in html
    assert_owner_hidden(html, seller)


def test_shared_hides_listings_the_member_can_no_longer_view(client, brk):
    seller, listing, broker = setup_deal(brk)
    hidden = brk.listing(seller, status="paused")
    in_room = brk.listing(seller, status="under_contract")
    buyer = brk.member("buyer")
    for l in (listing, hidden, in_room):
        _share(l, broker, buyer)
    brk.room(in_room, buyer)
    brk.login(client, buyer)
    html = html_of(client.get(SHARED))
    assert listing.ref in html and in_room.ref in html and hidden.ref not in html


def test_shared_shows_only_my_shares(client, brk):
    _, listing, broker = setup_deal(brk)
    me, other = brk.member("buyer"), brk.member("buyer")
    _share(listing, broker, other, note="For the other buyer")
    brk.login(client, me)
    html = html_of(client.get(SHARED))
    assert "For the other buyer" not in html and listing.ref not in html
    assert "Nothing shared with you yet." in html and 'href="/brokerage/deals"' in html
