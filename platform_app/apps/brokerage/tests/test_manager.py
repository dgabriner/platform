"""Manager Mode: dashboard counts, QR invites, the member list and member actions."""
import datetime as dt
import html as htmllib
import re
from urllib.parse import unquote

import pytest

from platform_app.apps.brokerage import access, services
from platform_app.apps.brokerage.constants import INVITE_DEFAULT_DAYS, INVITE_DEFAULT_USES, PIN_RESET_HOURS
from platform_app.apps.brokerage.models.member import BrkInvite, Member
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

M = "/brokerage/manager"
ACTIONS = ("disable", "enable", "unlock", "role", "make_manager", "remove_manager", "pin_reset")
INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>")
INLINE_HANDLER = re.compile(r"\son[a-z]+\s*=", re.I)


def _html(resp):
    return resp.data.decode()


def _count():
    return db.session.execute(db.select(db.func.count()).select_from(BrkInvite)).scalar()


def _stat(html, key):
    m = re.search(r'data-count="%s"><b>(\d+)</b>' % re.escape(key), html)
    assert m, f"no {key} stat"
    return int(m.group(1))


def _url_from(html, input_id):
    m = re.search(r'id="%s" type="text" value="([^"]+)"' % re.escape(input_id), html)
    assert m, f"no #{input_id} input"
    return htmllib.unescape(m.group(1))


def _assert_clean_page(html):
    assert not INLINE_SCRIPT.search(html), "inline <script> found"
    assert not INLINE_HANDLER.search(html), "inline event handler found"


def _fast_hashes(app):
    """Bulk members in a test: a cheap hash keeps the test quick (it only affects this app)."""
    app.config["PASSWORD_HASH_METHOD"] = "pbkdf2:sha256:1"


def _other_workspace_member(make_workspace, make_user):
    ws = make_workspace("other-brokerage")
    user = make_user("outsider@test.local", "viewer", workspace=ws)
    m = Member(workspace_id=ws.id, user_id=user.id, phone_e164="+13125550199", pin_hash="x",
               display_name="Outside Person", company="Elsewhere Co", handle="ZZZZ", role="buyer")
    db.session.add(m)
    db.session.commit()
    return m


@pytest.fixture()
def mgr(brk):
    return brk.manager(name="Morgan Manager")


@pytest.fixture()
def signed_in(client, brk, mgr):
    brk.login(client, mgr)
    return mgr


# --- access control ------------------------------------------------------------------------
def _routes(target_id, invite_id):
    gets = [M, f"{M}/invites", f"{M}/invites/{invite_id}", f"{M}/members", f"{M}/members/{target_id}"]
    posts = [f"{M}/invites", f"{M}/invites/{invite_id}/revoke"]
    posts += [f"{M}/members/{target_id}/{a}" for a in ACTIONS]
    return gets, posts


@pytest.mark.parametrize("role", ["seller", "buyer", "broker"])
def test_non_managers_get_403_everywhere_and_change_nothing(client, brk, mgr, role):
    target = brk.member("seller", name="Tara Target", company="Target Energy LLC")
    invite, token = brk.invite(mgr, label="Expo", max_uses=5)
    me = brk.member(role)
    brk.login(client, me)
    gets, posts = _routes(target.id, invite.id)
    for url in gets:
        r = client.get(url)
        assert r.status_code == 403, url
        body = _html(r)
        assert "Tara Target" not in body and "Target Energy" not in body
        assert target.phone_e164[2:] not in body and access.format_phone(target.phone_e164) not in body
        assert token not in body
    for url in posts:
        r = client.post(url, data={"role": "broker", "label": "Sneaky", "max_uses": "5", "days": "7"})
        assert r.status_code == 403, url
    db.session.expire_all()
    assert _count() == 1 and invite.revoked_at is None
    assert target.status == "active" and target.role == "seller" and not target.is_manager
    assert me.status == "active" and not me.is_manager


def test_signed_out_redirects_to_brokerage_login(client, brk, mgr):
    target = brk.member("buyer")
    invite, _ = brk.invite(mgr)
    gets, posts = _routes(target.id, invite.id)
    for url in gets:
        r = client.get(url)
        assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"], url
    for url in posts:
        r = client.post(url, data={"role": "seller"})
        assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"], url
    db.session.expire_all()
    assert _count() == 1 and invite.revoked_at is None and target.status == "active"


def test_signed_in_non_member_is_refused(client, login, viewer):
    login(viewer)
    r = client.get(M)
    assert r.status_code == 403 and "Members only" in _html(r)


def test_disabled_manager_is_signed_out(client, brk):
    other = brk.manager(name="Other Manager")
    gone = brk.manager(name="Gone Manager")
    brk.login(client, gone)
    gone.status = "disabled"
    db.session.commit()
    r = client.get(M)
    assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"]
    assert other.is_manager


# --- dashboard -----------------------------------------------------------------------------
def test_dashboard_counts(client, brk, signed_in):
    mgr = signed_in
    s1, s2 = brk.member("seller"), brk.member("seller")
    brk.member("seller", status="disabled")
    b1 = brk.member("buyer")
    brk.member("broker")
    brk.manager(name="Second Manager", role="seller")
    brk.manager(name="Off Manager", status="disabled")
    l1, l2 = brk.listing(s1), brk.listing(s2)
    l3 = brk.listing(s1, status="paused")
    brk.listing(s2, status="closed")
    brk.room(l1, b1, stage="inquiry")
    brk.room(l2, b1, stage="negotiating")
    brk.room(l3, b1, stage="closed")
    brk.room(l1, mgr, stage="declined")
    brk.invite(mgr, max_uses=25)
    brk.invite(mgr, role="buyer")
    revoked, _ = brk.invite(mgr)
    revoked.revoked_at = utcnow()
    expired, _ = brk.invite(mgr)
    expired.expires_at = utcnow() - dt.timedelta(minutes=1)
    used, _ = brk.invite(mgr, max_uses=1)
    used.uses = 1
    db.session.commit()
    brk.invite(mgr, kind="pin_reset", member=s1)

    r = client.get(M)
    assert r.status_code == 200
    html = _html(r)
    _assert_clean_page(html)
    # active: sellers s1, s2 and Second Manager; buyers b1; brokers: one broker plus Morgan
    assert _stat(html, "seller") == 3 and _stat(html, "buyer") == 1 and _stat(html, "broker") == 2
    assert _stat(html, "managers") == 2
    assert _stat(html, "listings") == 2
    assert _stat(html, "rooms") == 2
    assert _stat(html, "invites") == 2
    assert "All 6 active members" in html


def test_dashboard_has_invite_form_with_defaults(client, signed_in):
    html = _html(client.get(M))
    assert 'action="/brokerage/manager/invites"' in html and 'method="post"' in html
    assert '<option value="">Let them choose</option>' in html
    for v in ("seller", "buyer", "broker"):
        assert f'<option value="{v}"' in html
    assert f'name="max_uses" value="{INVITE_DEFAULT_USES}"' in html
    assert f'name="days" value="{INVITE_DEFAULT_DAYS}"' in html
    assert 'inputmode="numeric"' in html and 'type="number"' in html


def test_dashboard_newest_members_and_recent_rooms(client, brk, signed_in):
    mgr = signed_in
    base = utcnow() - dt.timedelta(days=10)
    people = []
    for i in range(7):
        m = brk.member("buyer", name=f"Person Number{i}")
        m.created_at = base + dt.timedelta(hours=i)
        people.append(m)
    mgr.created_at = base - dt.timedelta(days=1)
    seller = brk.member("seller", name="Sally Seller")
    seller.created_at = base - dt.timedelta(days=2)
    db.session.commit()
    rooms = []
    for i in range(6):
        listing = brk.listing(seller)
        room = brk.room(listing, people[i])
        room.last_message_at = base + dt.timedelta(minutes=i)
        rooms.append(room)
    db.session.commit()

    html = _html(client.get(M))
    for i in (2, 3, 4, 5, 6):
        assert f"Person Number{i}" in html
        assert f'href="/brokerage/manager/members/{people[i].id}"' in html
    assert f'href="/brokerage/manager/members/{people[0].id}"' not in html
    assert f'href="/brokerage/manager/members/{people[1].id}"' not in html
    # newest first
    assert html.index("Person Number6") < html.index("Person Number2")
    for room in rooms[1:]:
        assert f'href="/brokerage/rooms/{room.id}"' in html
    assert f'href="/brokerage/rooms/{rooms[0].id}"' not in html
    assert html.index(f"/brokerage/rooms/{rooms[5].id}") < html.index(f"/brokerage/rooms/{rooms[1].id}")
    # labels come from label_for with the manager as viewer: real names plus handles
    assert f"Sally Seller (Seller {seller.handle})" in html
    assert f"Person Number5 (Buyer {people[5].handle})" in html


def test_dashboard_with_nothing_yet(client, signed_in):
    html = _html(client.get(M))
    assert "No deal rooms yet." in html and "Morgan Manager" in html


# --- invites: create --------------------------------------------------------------------------
@pytest.mark.parametrize("role", ["", "seller", "buyer", "broker"])
def test_create_invite_each_role(client, signed_in, role):
    r = client.post(f"{M}/invites", data={"role": role, "label": "  Expo booth  ", "max_uses": "40", "days": "3"})
    assert r.status_code == 302
    invite = db.session.execute(db.select(BrkInvite)).scalar_one()
    assert r.headers["Location"].endswith(f"/brokerage/manager/invites/{invite.id}")
    assert invite.kind == "join" and invite.role == role and invite.label == "Expo booth"
    assert invite.max_uses == 40 and invite.uses == 0 and invite.created_by_id == signed_in.id
    assert invite.member_id is None and invite.listing_id is None
    left = invite.expires_at - utcnow()
    assert dt.timedelta(days=2, hours=23) < left <= dt.timedelta(days=3)
    page = client.get(r.headers["Location"])
    assert "Invite ready" in _html(page)


def test_create_invite_with_defaults(client, signed_in):
    r = client.post(f"{M}/invites", data={"role": "", "label": "",
                                          "max_uses": str(INVITE_DEFAULT_USES), "days": str(INVITE_DEFAULT_DAYS)})
    assert r.status_code == 302
    invite = db.session.execute(db.select(BrkInvite)).scalar_one()
    assert invite.max_uses == INVITE_DEFAULT_USES and invite.role == "" and invite.label == ""
    left = invite.expires_at - utcnow()
    assert dt.timedelta(days=INVITE_DEFAULT_DAYS) - dt.timedelta(minutes=5) < left <= dt.timedelta(days=INVITE_DEFAULT_DAYS)


@pytest.mark.parametrize("data, words", [
    ({"max_uses": "0"}, "Uses must be"),
    ({"max_uses": "501"}, "Uses must be"),
    ({"max_uses": "abc"}, "Uses must be"),
    ({"max_uses": ""}, "Uses must be"),
    ({"max_uses": "2.5"}, "Uses must be"),
    ({"days": "0"}, "Days must be"),
    ({"days": "91"}, "Days must be"),
    ({"days": "nan"}, "Days must be"),
    ({"days": "inf"}, "Days must be"),
    ({"days": "soon"}, "Days must be"),
    ({"days": ""}, "Days must be"),
    ({"role": "manager"}, "Pick seller"),
    ({"role": "owner"}, "Pick seller"),
])
def test_create_invite_refuses_bad_input(client, signed_in, data, words):
    form = {"role": "buyer", "label": "Keep me", "max_uses": "10", "days": "7"}
    form.update(data)
    r = client.post(f"{M}/invites", data=form)
    assert r.status_code == 400
    html = _html(r)
    assert words in html and 'role="alert"' in html
    assert 'value="Keep me"' in html  # what they typed comes back
    assert _count() == 0


# --- invites: list --------------------------------------------------------------------------
def test_invites_list(client, brk, signed_in):
    mgr = signed_in
    other = brk.manager(name="Olive Other")
    older, _ = brk.invite(mgr, label="Older expo", role="seller", max_uses=10)
    older.created_at = utcnow() - dt.timedelta(days=2)
    newer, _ = brk.invite(other, label="Newer expo", max_uses=25)
    newer.uses = 3
    dead, _ = brk.invite(mgr, label="Dead one")
    dead.revoked_at = utcnow()
    db.session.commit()
    reset, _ = brk.invite(mgr, kind="pin_reset", member=other)

    r = client.get(f"{M}/invites")
    assert r.status_code == 200
    html = _html(r)
    _assert_clean_page(html)
    assert html.index("Newer expo") < html.index("Older expo")
    assert "They choose" in html and "Seller ·" in html
    assert "3/25 used" in html and "0/10 used" in html
    assert "Olive Other" in html and "Morgan Manager" in html
    assert ">revoked<" in html and ">active<" in html
    for inv in (older, newer, dead):
        assert f'href="/brokerage/manager/invites/{inv.id}"' in html
    assert f'data-invite="{reset.id}"' not in html  # PIN reset links are not join invites
    assert 'name="max_uses"' in html  # the create form is here too


def test_invites_list_is_capped(client, brk, signed_in):
    for i in range(101):
        services.create_invite(created_by=signed_in, label=f"Bulk {i}")
    db.session.commit()
    html = _html(client.get(f"{M}/invites"))
    assert html.count("data-invite=") == 100
    assert "Showing the newest 100 of 101." in html


def test_invites_list_empty(client, signed_in):
    assert "No invites yet." in _html(client.get(f"{M}/invites"))


# --- invites: show and revoke -----------------------------------------------------------------
def test_invite_show_has_qr_and_working_link(client, brk, signed_in):
    invite, token = brk.invite(signed_in, label="Spring expo", role="buyer", max_uses=25)
    r = client.get(f"{M}/invites/{invite.id}")
    assert r.status_code == 200
    assert r.headers["Cache-Control"] == "no-store" and r.headers["Referrer-Policy"] == "no-referrer"
    html = _html(r)
    _assert_clean_page(html)
    assert '<div class="brk-qr"><svg' in html
    url = _url_from(html, "invite-url")
    assert url.startswith("http") and "/brokerage/join/" in url
    got = url.rsplit("/join/", 1)[1]
    assert got == token and services.find_invite(got) is invite
    assert 'data-copy="#invite-url"' in html
    assert f'data-share-url="{url}"' in html and "data-share-title=" in html and " hidden " in html
    assert "Scan to join. You will pick a PIN." in html
    assert "Spring expo" in html and "Buyer" in html and "0 of 25" in html
    assert f'action="/brokerage/manager/invites/{invite.id}/revoke"' in html and "data-confirm=" in html


def test_invite_show_uses_public_url(client, brk, app, signed_in):
    app.config["BROKERAGE_PUBLIC_URL"] = "https://brokerage.example.test/"
    invite, token = brk.invite(signed_in)
    url = _url_from(_html(client.get(f"{M}/invites/{invite.id}")), "invite-url")
    assert url == f"https://brokerage.example.test/brokerage/join/{token}"


def test_invite_show_after_secret_key_change(client, brk, app, signed_in):
    invite, token = brk.invite(signed_in, label="Old key")
    app.config["SECRET_KEY"] = "rotated-secret"
    brk.login(client, signed_in)  # the old session cookie was signed with the old key
    r = client.get(f"{M}/invites/{invite.id}")
    assert r.status_code == 200
    html = _html(r)
    assert "This link can no longer be shown" in html
    assert "<svg" not in html and token not in html and 'id="invite-url"' not in html
    assert r.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("state", ["revoked", "expired", "used up"])
def test_invite_show_dead_invite_has_no_qr(client, brk, signed_in, state):
    invite, token = brk.invite(signed_in, max_uses=2)
    if state == "revoked":
        invite.revoked_at = utcnow()
    elif state == "expired":
        invite.expires_at = utcnow() - dt.timedelta(seconds=5)
    else:
        invite.uses = 2
    db.session.commit()
    html = _html(client.get(f"{M}/invites/{invite.id}"))
    assert f"This invite is {state}" in html
    assert "<svg" not in html and token not in html and "/revoke" not in html


def test_pin_reset_invite_is_not_shown_or_revoked_here(client, brk, signed_in):
    target = brk.member("buyer")
    invite, _ = brk.invite(signed_in, kind="pin_reset", member=target)
    assert client.get(f"{M}/invites/{invite.id}").status_code == 404
    assert client.post(f"{M}/invites/{invite.id}/revoke").status_code == 404
    db.session.expire_all()
    assert invite.revoked_at is None


def test_invite_of_other_workspace_or_missing_is_404(client, signed_in, make_workspace):
    ws = make_workspace("other-brokerage")
    foreign = BrkInvite(workspace_id=ws.id, token_hash="f" * 64, token_prefix="foreignprefx", kind="join",
                        max_uses=5, expires_at=utcnow() + dt.timedelta(days=3))
    db.session.add(foreign)
    db.session.commit()
    assert client.get(f"{M}/invites/{foreign.id}").status_code == 404
    assert client.post(f"{M}/invites/{foreign.id}/revoke").status_code == 404
    db.session.expire_all()
    assert foreign.revoked_at is None
    assert client.get(f"{M}/invites/99999").status_code == 404
    assert client.post(f"{M}/invites/99999/revoke").status_code == 404


def test_revoke_invite(client, brk, signed_in):
    invite, token = brk.invite(signed_in, label="Stop me")
    r = client.post(f"{M}/invites/{invite.id}/revoke")
    assert r.status_code == 302 and r.headers["Location"].endswith("/brokerage/manager/invites")
    db.session.expire_all()
    first = invite.revoked_at
    assert first is not None and invite.state == "revoked" and services.find_invite(token) is None
    assert "Invite revoked" in _html(client.get(f"{M}/invites"))
    r = client.post(f"{M}/invites/{invite.id}/revoke")
    assert r.status_code == 302
    db.session.expire_all()
    assert invite.revoked_at == first  # not moved
    assert "already revoked" in _html(client.get(f"{M}/invites"))


def test_revoke_is_post_only(client, brk, signed_in):
    invite, _ = brk.invite(signed_in)
    assert client.get(f"{M}/invites/{invite.id}/revoke").status_code == 405


# --- members list ---------------------------------------------------------------------------
def test_members_search_and_filters(client, brk, signed_in):
    alice = brk.member("seller", name="Alice Alpha", company="Sunbeam Power")
    bob = brk.member("buyer", name="Bob Bravo", company="Grid Buyers Inc")
    cara = brk.member("broker", name="Cara Charlie", status="disabled")
    dan = brk.manager(name="Dan Delta", role="buyer")
    cara.handle = "QWXY"  # letters only: a handle with digits could also match phone numbers
    db.session.commit()

    def ids(**params):
        html = _html(client.get(f"{M}/members", query_string=params))
        return {int(x) for x in re.findall(r'data-member="(\d+)"', html)}

    everyone = {alice.id, bob.id, cara.id, dan.id, signed_in.id}
    assert ids() == everyone
    assert ids(q="alice") == {alice.id}
    assert ids(q="BRAVO") == {bob.id}
    assert ids(q="sunbeam") == {alice.id}
    assert ids(q=cara.handle) == {cara.id}
    assert ids(q=cara.handle.lower()) == {cara.id}
    assert ids(q=access.format_phone(bob.phone_e164)) == {bob.id}
    assert ids(q=bob.phone_e164[-7:]) == {bob.id}
    assert ids(q="%") == set() and ids(q="_") == set()  # wildcards are plain text
    assert ids(q="nobody here") == set()
    assert ids(role="seller") == {alice.id}
    assert ids(role="broker") == {cara.id, signed_in.id}
    assert ids(role="manager") == {dan.id, signed_in.id}
    assert ids(status="disabled") == {cara.id}
    assert ids(status="active") == everyone - {cara.id}
    assert ids(role="broker", status="active") == {signed_in.id}
    assert ids(role="bogus", status="bogus") == everyone  # unknown filters are ignored


def test_members_rows_show_pills_and_last_sign_in(client, brk, signed_in):
    locked = brk.member("buyer", name="Lou Locked")
    locked.hard_locked = True
    soft = brk.member("buyer", name="Sid Soft")
    soft.locked_until = utcnow() + dt.timedelta(minutes=10)
    stale = brk.member("buyer", name="Stan Stale")
    stale.locked_until = utcnow() - dt.timedelta(minutes=10)
    off = brk.member("seller", name="Olga Off", status="disabled")
    signed_in.last_login_at = utcnow()
    db.session.commit()
    r = client.get(f"{M}/members")
    assert r.status_code == 200
    html = _html(r)
    _assert_clean_page(html)

    def row(m):
        start = html.index(f'data-member="{m.id}"')
        return html[start:html.index("</li>", start)]

    assert ">Locked<" in row(locked) and ">Locked<" in row(soft) and ">Locked<" not in row(stale)
    assert ">Disabled<" in row(off) and ">Active<" in row(locked)
    assert ">Manager<" in row(signed_in) and ">Manager<" not in row(off)
    assert "Last sign-in: never" in row(off)
    assert "Last sign-in: never" not in row(signed_in)
    assert off.handle in row(off) and "Seller" in row(off)


def test_members_paging(client, brk, app, signed_in):
    _fast_hashes(app)
    base = utcnow() - dt.timedelta(days=5)
    made = []
    for i in range(54):
        m = brk.member("buyer", name=f"Bulk {i:02d}")
        m.created_at = base + dt.timedelta(minutes=i)
        made.append(m)
    signed_in.created_at = base - dt.timedelta(days=1)
    db.session.commit()

    first = _html(client.get(f"{M}/members"))
    assert first.count('data-member="') == 50 and "Page 1 of 2" in first
    assert 'data-total="55"' in first
    assert "page=2" in first and 'rel="prev"' not in first
    assert f'data-member="{made[53].id}"' in first  # newest first
    second = _html(client.get(f"{M}/members?page=2"))
    assert second.count('data-member="') == 5 and "Page 2 of 2" in second and 'rel="next"' not in second
    assert f'data-member="{signed_in.id}"' in second
    # filters ride along with paging links
    filtered = _html(client.get(f"{M}/members?q=bulk&status=active"))
    assert "page=2" in filtered and "q=bulk" in filtered and "status=active" in filtered
    assert 'data-total="54"' in filtered
    # bad or huge page numbers land on a real page
    assert "Page 1 of 2" in _html(client.get(f"{M}/members?page=abc"))
    assert "Page 2 of 2" in _html(client.get(f"{M}/members?page=999999999"))
    assert "Page 1 of 2" in _html(client.get(f"{M}/members?page=-3"))


def test_members_list_never_shows_other_workspace(client, signed_in, make_workspace, make_user):
    outsider = _other_workspace_member(make_workspace, make_user)
    html = _html(client.get(f"{M}/members?q=outside"))
    assert "Outside Person" not in html and f'data-member="{outsider.id}"' not in html


# --- member detail ----------------------------------------------------------------------------
def test_member_show_identity_and_activity(client, brk, signed_in):
    target = brk.member("seller", name="Pat Seller", company="Acme Energy")
    target.invited_by_id = signed_in.id
    target.last_login_at = utcnow() - dt.timedelta(days=1)
    db.session.commit()
    buyer = brk.member("buyer")
    l1, l2 = brk.listing(target), brk.listing(target, status="paused")
    room = brk.room(l1, buyer)
    r = client.get(f"{M}/members/{target.id}")
    assert r.status_code == 200
    html = _html(r)
    _assert_clean_page(html)
    assert "Pat Seller" in html and "Acme Energy" in html and target.handle in html
    assert access.format_phone(target.phone_e164) in html
    assert f'href="tel:{target.phone_e164}"' in html
    assert f"Seller {target.handle}" in html
    assert f'href="/brokerage/manager/members/{signed_in.id}">Morgan Manager</a>' in html
    assert "Never" not in html.split("Last sign-in</dt>")[1][:40]
    assert _stat(html, "listings") == 2 and _stat(html, "rooms") == 1
    assert f'href="/brokerage/deals/{l1.ref}"' in html and f'href="/brokerage/deals/{l2.ref}"' in html
    assert f'href="/brokerage/rooms/{room.id}"' in html and "as seller" in html
    for action in ("pin_reset", "make_manager", "disable", "role"):
        assert f'action="/brokerage/manager/members/{target.id}/{action}"' in html
    assert f"/{target.id}/enable" not in html and f"/{target.id}/remove_manager" not in html
    assert f"/{target.id}/unlock" not in html  # nothing to unlock


def test_member_show_title_has_no_name(client, brk, signed_in):
    target = brk.member("seller", name="Tilda Titleless")
    html = _html(client.get(f"{M}/members/{target.id}"))
    assert re.search(r"<title>(.*?)</title>", html, re.S).group(1) == "Member · Counterparty"
    assert "Tilda Titleless" in html  # still named on the page itself


def test_member_show_buttons_follow_state(client, brk, signed_in):
    off = brk.member("buyer", status="disabled")
    off.hard_locked = True
    other_mgr = brk.manager(name="Other Boss")
    db.session.commit()
    html = _html(client.get(f"{M}/members/{off.id}"))
    assert f"/{off.id}/enable" in html and f"/{off.id}/disable" not in html
    assert f"/{off.id}/unlock" in html and f"/{off.id}/pin_reset" not in html
    assert "Locked until a manager unlocks" in html and "Not recorded" in html
    html = _html(client.get(f"{M}/members/{other_mgr.id}"))
    assert f"/{other_mgr.id}/remove_manager" in html and f"/{other_mgr.id}/make_manager" not in html
    mine = _html(client.get(f"{M}/members/{signed_in.id}"))
    assert f"/{signed_in.id}/disable" not in mine and f"/{signed_in.id}/remove_manager" not in mine
    assert "(you)" in mine


def test_member_show_other_workspace_or_missing_is_404(client, signed_in, make_workspace, make_user):
    outsider = _other_workspace_member(make_workspace, make_user)
    r = client.get(f"{M}/members/{outsider.id}")
    assert r.status_code == 404 and "Outside Person" not in _html(r)
    assert client.get(f"{M}/members/99999").status_code == 404


# --- member actions ----------------------------------------------------------------------------
def _act(client, member, action, **data):
    return client.post(f"{M}/members/{member.id}/{action}", data=data)


def test_disable_and_enable(client, brk, signed_in):
    target = brk.member("buyer", name="Dee Disable")
    rev = target.user.auth_rev or 0
    r = _act(client, target, "disable")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/brokerage/manager/members/{target.id}")
    db.session.expire_all()
    assert target.status == "disabled" and target.user.auth_rev == rev + 1
    assert "signed out everywhere" in _html(client.get(r.headers["Location"]))
    r = _act(client, target, "enable")
    assert r.status_code == 302
    db.session.expire_all()
    assert target.status == "active"
    assert "active again" in _html(client.get(r.headers["Location"]))


def test_disable_ends_the_members_sessions(client, app, brk, signed_in):
    target = brk.member("seller", name="Sue Session")
    theirs = app.test_client()
    brk.login(theirs, target)
    assert theirs.get("/brokerage/").status_code == 200
    _act(client, target, "disable")
    r = theirs.get("/brokerage/")
    assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"]
    # Even once re-enabled, the old session stays ended: they sign in again.
    _act(client, target, "enable")
    r = theirs.get("/brokerage/deals")
    assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"]


def test_disable_old_session_ended_even_if_enabled_before_next_request(client, app, brk, signed_in):
    target = brk.member("buyer")
    theirs = app.test_client()
    brk.login(theirs, target)
    _act(client, target, "disable")
    _act(client, target, "enable")
    r = theirs.get("/brokerage/")
    assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"]


def test_cannot_disable_yourself(client, signed_in):
    r = _act(client, signed_in, "disable")
    assert r.status_code == 302
    db.session.expire_all()
    assert signed_in.status == "active"
    assert "cannot disable yourself" in _html(client.get(r.headers["Location"]))


def test_unlock(client, brk, signed_in):
    target = brk.member("buyer")
    target.failed_pins, target.hard_locked = 10, True
    target.locked_until = utcnow() + dt.timedelta(minutes=10)
    db.session.commit()
    assert services.lock_state(target) == "hard"
    r = _act(client, target, "unlock")
    assert r.status_code == 302
    db.session.expire_all()
    assert services.lock_state(target) is None and target.failed_pins == 0 and not target.hard_locked
    assert "try their PIN again" in _html(client.get(r.headers["Location"]))


@pytest.mark.parametrize("new_role", ["seller", "buyer", "broker"])
def test_change_role(client, brk, signed_in, new_role):
    target = brk.member("buyer" if new_role != "buyer" else "seller")
    r = _act(client, target, "role", role=new_role)
    assert r.status_code == 302
    db.session.expire_all()
    assert target.role == new_role and not target.is_manager
    assert f"is now a {new_role}" in _html(client.get(r.headers["Location"]))


@pytest.mark.parametrize("bad", ["", "manager", "owner", "SELLER"])
def test_change_role_refuses_bad_values(client, brk, signed_in, bad):
    target = brk.member("buyer")
    r = _act(client, target, "role", role=bad)
    assert r.status_code == 302
    db.session.expire_all()
    assert target.role == "buyer" and not target.is_manager
    assert "Pick seller, buyer or broker" in _html(client.get(r.headers["Location"]))


def test_make_and_remove_manager(client, brk, signed_in):
    target = brk.member("broker", name="Nia Next")
    _act(client, target, "make_manager")
    db.session.expire_all()
    assert target.is_manager and target.role == "broker"
    assert "is now a manager" in _html(client.get(f"{M}/members/{target.id}"))
    _act(client, target, "remove_manager")
    db.session.expire_all()
    assert not target.is_manager


def test_promoted_member_gains_and_loses_manager_mode(client, app, brk, signed_in):
    target = brk.member("seller")
    theirs = app.test_client()
    brk.login(theirs, target)
    assert theirs.get(M).status_code == 403
    _act(client, target, "make_manager")
    assert theirs.get(M).status_code == 200
    _act(client, target, "remove_manager")
    assert theirs.get(M).status_code == 403


def test_cannot_remove_your_own_manager_flag(client, signed_in):
    r = _act(client, signed_in, "remove_manager")
    assert r.status_code == 302
    db.session.expire_all()
    assert signed_in.is_manager
    assert "cannot remove your own manager access" in _html(client.get(r.headers["Location"]))


def test_manager_can_change_their_own_role(client, signed_in):
    _act(client, signed_in, "role", role="seller")
    db.session.expire_all()
    assert signed_in.role == "seller" and signed_in.is_manager


@pytest.mark.parametrize("action", ["delete", "promote", "DISABLE", "owner"])
def test_unknown_action_is_404(client, brk, signed_in, action):
    target = brk.member("buyer")
    assert _act(client, target, action).status_code == 404
    db.session.expire_all()
    assert target.status == "active" and not target.is_manager


@pytest.mark.parametrize("action", ACTIONS)
def test_actions_on_other_workspace_member_are_404(client, signed_in, make_workspace, make_user, action):
    outsider = _other_workspace_member(make_workspace, make_user)
    r = _act(client, outsider, action, role="seller")
    assert r.status_code == 404 and "Outside Person" not in _html(r)
    db.session.expire_all()
    assert outsider.status == "active" and outsider.role == "buyer" and not outsider.is_manager
    assert db.session.execute(db.select(BrkInvite).filter_by(member_id=outsider.id)).first() is None


@pytest.mark.parametrize("action", ACTIONS)
def test_actions_on_missing_member_are_404(client, signed_in, action):
    assert client.post(f"{M}/members/99999/{action}").status_code == 404


def test_actions_are_post_only(client, brk, signed_in):
    target = brk.member("buyer")
    assert client.get(f"{M}/members/{target.id}/disable").status_code == 405


# --- PIN reset link ------------------------------------------------------------------------------
def test_pin_reset_link(client, brk, signed_in):
    target = brk.member("buyer", name="Rita Reset")
    r = _act(client, target, "pin_reset")
    assert r.status_code == 200
    assert r.headers["Cache-Control"] == "no-store" and r.headers["Referrer-Policy"] == "no-referrer"
    html = _html(r)
    _assert_clean_page(html)
    assert '<div class="brk-qr"><svg' in html
    url = _url_from(html, "pin-url")
    assert "/brokerage/pin/" in url
    token = url.rsplit("/pin/", 1)[1]
    invite = services.find_invite(token, "pin_reset")
    assert invite is not None and invite.member_id == target.id and invite.max_uses == 1
    assert invite.created_by_id == signed_in.id
    assert services.find_invite(token) is None  # not a join link
    assert 'data-copy="#pin-url"' in html
    m = re.search(r'href="(sms:[^"]+)"', html)
    assert m, "no sms: link"
    sms = htmllib.unescape(m.group(1))
    assert sms.startswith(f"sms:{target.phone_e164}?&body=")
    body = unquote(sms.split("body=", 1)[1])
    # test-change (cp4, approved T2): outbound texts use the brand name, by default Counterparty
    assert body == f"Use this link to set a new Counterparty PIN: {url}"
    assert f"expires in {PIN_RESET_HOURS} hours" in html and "works once" in html
    left = invite.expires_at - utcnow()
    assert dt.timedelta(hours=PIN_RESET_HOURS - 1) < left <= dt.timedelta(hours=PIN_RESET_HOURS)


def test_pin_text_and_qr_labels_use_the_configured_brand_name(app, client, brk, signed_in):
    app.config["BROKERAGE_BRAND_NAME"] = "Basis"
    html = _html(_act(client, brk.member("buyer"), "pin_reset"))
    url = _url_from(html, "pin-url")
    sms = htmllib.unescape(re.search(r'href="(sms:[^"]+)"', html).group(1))
    assert unquote(sms.split("body=", 1)[1]) == f"Use this link to set a new Basis PIN: {url}"
    assert "<title>Set a new Basis PIN</title>" in html
    invite, _ = brk.invite(signed_in)
    page = _html(client.get(f"{M}/invites/{invite.id}"))
    assert "<title>Join Basis</title>" in page
    assert "Anonymous Brokerage" not in html + page and "Counterparty" not in unquote(sms)


def test_new_pin_reset_link_ends_older_ones_for_that_member_only(client, brk, signed_in):
    target, bystander = brk.member("buyer"), brk.member("seller")
    _, theirs = brk.invite(signed_in, kind="pin_reset", member=bystander)
    first = _url_from(_html(_act(client, target, "pin_reset")), "pin-url").rsplit("/pin/", 1)[1]
    second = _url_from(_html(_act(client, target, "pin_reset")), "pin-url").rsplit("/pin/", 1)[1]
    db.session.expire_all()
    assert first != second
    assert services.find_invite(first, "pin_reset") is None
    assert services.find_invite(second, "pin_reset").member_id == target.id
    assert services.find_invite(theirs, "pin_reset").member_id == bystander.id


def test_pin_reset_link_is_not_a_join_invite_in_lists(client, brk, signed_in):
    target = brk.member("buyer")
    _act(client, target, "pin_reset")
    invite = db.session.execute(db.select(BrkInvite).filter_by(kind="pin_reset")).scalar_one()
    assert client.get(f"{M}/invites/{invite.id}").status_code == 404
    assert f'data-invite="{invite.id}"' not in _html(client.get(f"{M}/invites"))
    assert _stat(_html(client.get(M)), "invites") == 0


def test_pin_reset_refused_for_disabled_member(client, brk, signed_in):
    target = brk.member("buyer", status="disabled")
    r = _act(client, target, "pin_reset")
    assert r.status_code == 302
    assert "Enable this member" in _html(client.get(r.headers["Location"]))
    assert _count() == 0


def test_pin_reset_link_for_yourself(client, signed_in):
    r = _act(client, signed_in, "pin_reset")
    assert r.status_code == 200 and "/brokerage/pin/" in _html(r)
