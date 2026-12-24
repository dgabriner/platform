"""Contacts slice: a broker's private contact list, adding one or a pasted list, edit and delete.

Phones are fictional (555-01xx). Contacts are private: another broker, and even a manager,
gets 404 on someone else's contact and never sees it in a list."""
import pytest
from sqlalchemy import event

from platform_app.apps.brokerage import access
from platform_app.apps.brokerage.models.contact import Contact
from platform_app.apps.brokerage.models.listing import Share
from platform_app.apps.brokerage.views import contacts as contacts_view
from platform_app.core.extensions import db

BASE = "/brokerage/contacts"
NEW = BASE + "/new"
AREAS = ("202", "212", "312", "415", "512", "617", "713", "808")


def add(owner, phone, name="Casey Contact", company=None, notes=None):
    c = Contact(workspace_id=owner.workspace_id, owner_id=owner.id, name=name, phone_e164=phone,
                company=company, notes=notes)
    db.session.add(c)
    db.session.commit()
    return c


def contacts_of(owner):
    return db.session.execute(
        db.select(Contact).filter_by(owner_id=owner.id).order_by(Contact.id)).scalars().all()


def fake_phone(i):
    """The i-th fictional number: (AREA) 555-01xx, 800 of them."""
    return f"+1{AREAS[i // 100]}55501{i % 100:02d}"


def html_of(r):
    return r.data.decode()


# --- access control ------------------------------------------------------------------------------
def test_signed_out_goes_to_brokerage_login(client, brk):
    broker = brk.member("broker")
    c = add(broker, brk.phone())
    for method, url in [("get", BASE), ("get", NEW), ("post", NEW), ("get", f"{BASE}/{c.id}/edit"),
                        ("post", f"{BASE}/{c.id}/edit"), ("post", f"{BASE}/{c.id}/delete")]:
        r = getattr(client, method)(url)
        assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"], url
    assert len(contacts_of(broker)) == 1


@pytest.mark.parametrize("role", ["buyer", "seller"])
def test_buyers_and_sellers_get_403(client, brk, role):
    broker = brk.member("broker")
    c = add(broker, brk.phone())
    me = brk.member(role)
    brk.login(client, me)
    for method, url in [("get", BASE), ("get", NEW), ("get", f"{BASE}/{c.id}/edit"),
                        ("post", f"{BASE}/{c.id}/edit"), ("post", f"{BASE}/{c.id}/delete")]:
        assert getattr(client, method)(url).status_code == 403, url
    r = client.post(NEW, data={"name": "Sneaky", "phone": "(415) 555-0142"})
    assert r.status_code == 403
    assert db.session.execute(db.select(db.func.count()).select_from(Contact)).scalar() == 1


def test_manager_of_any_role_can_use_contacts(client, brk):
    mgr = brk.manager(role="buyer")
    brk.login(client, mgr)
    assert client.get(BASE).status_code == 200
    r = client.post(NEW, data={"name": "Mo Manager Contact", "phone": "(415) 555-0142"})
    assert r.status_code == 302 and [c.name for c in contacts_of(mgr)] == ["Mo Manager Contact"]


def test_other_broker_and_manager_get_404(client, brk):
    owner = brk.member("broker", name="Olive Owner")
    c = add(owner, "+14155550142", name="Private Pat", company="Secret Co")
    other, mgr = brk.member("broker"), brk.manager()
    for intruder in (other, mgr):
        brk.login(client, intruder)
        assert client.get(f"{BASE}/{c.id}/edit").status_code == 404
        assert client.post(f"{BASE}/{c.id}/edit", data={"name": "Hacked", "phone": "4155550143"}).status_code == 404
        assert client.post(f"{BASE}/{c.id}/delete").status_code == 404
        html = html_of(client.get(BASE))
        assert "Private Pat" not in html and "Secret Co" not in html and "555-0142" not in html
        brk.logout(client)
    db.session.expire_all()
    assert db.session.get(Contact, c.id).name == "Private Pat"
    brk.login(client, owner)
    for missing in ("999999", "0", str(2**31), "99999999999999999999"):  # huge ids are 404, not a driver error
        assert client.get(f"{BASE}/{missing}/edit").status_code == 404, missing
        assert client.post(f"{BASE}/{missing}/delete").status_code == 404, missing


# --- the list ------------------------------------------------------------------------------------
def test_list_shows_own_contacts_sorted_with_links(client, brk):
    broker, other = brk.member("broker"), brk.member("broker")
    add(broker, "+14155550142", name="carol Cruz", company="Cruz Energy")
    add(broker, "+14155550143", name="Alice Able")
    add(broker, "+14155550144", name="bob Baker")
    add(other, "+14155550145", name="Zed Secret")
    brk.login(client, broker)
    r = client.get(BASE)
    html = html_of(r)
    assert r.status_code == 200
    assert html.index("Alice Able") < html.index("bob Baker") < html.index("carol Cruz")
    assert "Zed Secret" not in html and "555-0145" not in html
    assert "(415) 555-0142" in html and "Cruz Energy" in html
    assert 'href="tel:+14155550142"' in html and 'href="sms:+14155550142?&amp;body="' in html
    c = contacts_of(broker)[0]
    assert f'href="/brokerage/contacts/{c.id}/edit"' in html
    assert 'class="brk-avatar"' in html and ">C</a>" in html  # initial avatar, upper case
    assert 'href="/brokerage/contacts/new"' in html and "Add contact" in html
    assert "<script>" not in html.split("vendor/htmx.min.js")[0]


def test_member_pill_only_for_active_members_and_names_stay_private(client, brk):
    broker = brk.member("broker")
    active = brk.member("buyer", name="Real Member Name", company="Secret Holdings")
    paused = brk.member("buyer", status="disabled")
    add(broker, active.phone_e164, name="My Name For Them")
    add(broker, paused.phone_e164, name="Paused Pal")
    add(broker, brk.phone(), name="Not A Member")
    brk.login(client, broker)
    html = html_of(client.get(BASE))
    assert html.count('<span class="brk-pill ok">Member</span>') == 1
    row = html.split("My Name For Them")[1].split("</li>")[0]
    assert ">Member<" in row
    assert "Real Member Name" not in html and "Secret Holdings" not in html


def _count_queries(app, fn):
    seen = []

    def before(conn, cursor, statement, params, context, executemany):
        seen.append(statement)
    engine = db.engine
    event.listen(engine, "before_cursor_execute", before)
    try:
        fn()
    finally:
        event.remove(engine, "before_cursor_execute", before)
    return seen


def test_member_pills_use_one_query_for_the_page(app, client, brk):
    broker = brk.member("broker")
    brk.login(client, broker)
    m = brk.member("buyer")
    add(broker, m.phone_e164, name="Only One")
    client.get(BASE)  # warm up
    one = _count_queries(app, lambda: client.get(BASE))
    for i in range(5):
        add(broker, brk.member("buyer").phone_e164, name=f"Many {i}")
    many = _count_queries(app, lambda: client.get(BASE))
    assert len(many) == len(one)
    html = html_of(client.get(BASE))
    assert html.count('<span class="brk-pill ok">Member</span>') == 6


def test_search_by_name_company_and_digits(client, brk):
    broker = brk.member("broker")
    add(broker, "+14155550142", name="Alice Able", company="Acme Gas")
    add(broker, "+12125550143", name="Bob Baker", company="Zenith Power")
    add(broker, "+13125550144", name="Ann 50% Off")
    brk.login(client, broker)

    def names(q):
        html = html_of(client.get(BASE, query_string={"q": q}))
        return [n for n in ("Alice Able", "Bob Baker", "Ann 50% Off") if n in html]
    assert names("ali") == ["Alice Able"]
    assert names("ZEN") == ["Bob Baker"]
    assert names("acme") == ["Alice Able"]
    assert names("(415) 555") == ["Alice Able"]
    assert names("212-555-0143") == ["Bob Baker"]
    assert names("555") == ["Alice Able", "Bob Baker", "Ann 50% Off"]
    assert names("%") == ["Ann 50% Off"]   # LIKE wildcards are escaped
    assert names("_") == []
    assert names("n 5") == ["Ann 50% Off"]  # mixed text is a name search, not a digit search
    html = html_of(client.get(BASE, query_string={"q": "nobody"}))
    assert "No contacts match your search." in html and 'value="nobody"' in html


def test_empty_state(client, brk):
    brk.login(client, brk.member("broker"))
    html = html_of(client.get(BASE))
    assert "No contacts yet." in html and "Add contact" in html


# --- add one -------------------------------------------------------------------------------------
def test_add_contact(client, brk):
    broker = brk.member("broker")
    brk.login(client, broker)
    form = html_of(client.get(NEW))
    assert 'name="csrf_token"' in form and 'type="tel"' in form and 'inputmode="tel"' in form
    assert 'name="mode" value="bulk"' in form and "Paste a list" in form
    r = client.post(NEW, data={"name": "  Pat Prospect ", "phone": "(415) 555-0142", "company": "Prospect Co",
                               "notes": "Met at the expo"})
    assert r.status_code == 302 and r.headers["Location"].endswith(BASE)
    [c] = contacts_of(broker)
    assert (c.name, c.phone_e164, c.company, c.notes) == ("Pat Prospect", "+14155550142", "Prospect Co", "Met at the expo")
    assert c.workspace_id == access.workspace_id()
    html = html_of(client.get(BASE))
    assert "Added Pat Prospect." in html


def test_optional_fields_stay_empty(client, brk):
    broker = brk.member("broker")
    brk.login(client, broker)
    assert client.post(NEW, data={"name": "Pat", "phone": "+44 20 7946 0958"}).status_code == 302
    [c] = contacts_of(broker)
    assert c.company is None and c.notes is None and c.phone_e164 == "+442079460958"


@pytest.mark.parametrize("change, error", [
    ({"name": ""}, "Enter a name"),
    ({"name": "   "}, "Enter a name"),
    ({"name": "x" * 121}, "Enter a name"),
    ({"phone": ""}, "valid phone number"),
    ({"phone": "555-0123"}, "valid phone number"),
    ({"phone": "call me"}, "valid phone number"),
    ({"company": "c" * 161}, "company under 160"),
    ({"notes": "n" * 501}, "notes under 500"),
])
def test_add_contact_validation(client, brk, change, error):
    broker = brk.member("broker")
    brk.login(client, broker)
    data = {"name": "Val Idate", "phone": "(415) 555-0142", "company": "Co", "notes": "n"}
    data.update(change)
    r = client.post(NEW, data=data)
    html = html_of(r)
    assert r.status_code == 400 and error in html and "has-error" in html
    assert contacts_of(broker) == []
    if "name" not in change:
        assert 'value="Val Idate"' in html  # what they typed stays in the form


def test_duplicate_phone_is_an_error_on_the_phone_field(client, brk):
    broker = brk.member("broker")
    add(broker, "+14155550142", name="Old Name")
    brk.login(client, broker)
    r = client.post(NEW, data={"name": "New Name", "phone": "415.555.0142"})
    html = html_of(r)
    assert r.status_code == 400 and "already saved as Old Name" in html
    phone_field = html.split('name="phone"')[0].rsplit("<label", 1)[1]
    assert "has-error" in phone_field
    assert [c.name for c in contacts_of(broker)] == ["Old Name"]


def test_same_number_is_fine_for_two_brokers(client, brk):
    a, b = brk.member("broker"), brk.member("broker")
    add(a, "+14155550142")
    brk.login(client, b)
    assert client.post(NEW, data={"name": "Shared Friend", "phone": "4155550142"}).status_code == 302
    assert len(contacts_of(a)) == len(contacts_of(b)) == 1


def test_integrity_error_is_caught(client, brk, monkeypatch):
    broker = brk.member("broker")
    add(broker, "+14155550142", name="Old Name")
    monkeypatch.setattr(contacts_view, "_duplicate", lambda *a, **k: None)  # a race past the pre-check
    brk.login(client, broker)
    r = client.post(NEW, data={"name": "Racer", "phone": "4155550142"})
    assert r.status_code == 400 and "already in your contacts" in html_of(r)
    c = contacts_of(broker)[0]
    r = client.post(f"{BASE}/{c.id}/edit", data={"name": "Renamed", "phone": "4155550142"})
    assert r.status_code == 302  # the session is usable again after the rollback
    other = add(broker, "+14155550143", name="Other")
    r = client.post(f"{BASE}/{other.id}/edit", data={"name": "Other", "phone": "4155550142"})
    assert r.status_code == 400 and "already in your contacts" in html_of(r)
    assert sorted(c.name for c in contacts_of(broker)) == ["Other", "Renamed"]


def test_next_goes_back_only_to_brokerage_pages(client, brk):
    broker = brk.member("broker")
    brk.login(client, broker)
    target = "/brokerage/deals/D-AAAAA/share"
    html = html_of(client.get(NEW, query_string={"next": target}))
    assert f'name="next" value="{target}"' in html
    r = client.post(NEW, data={"name": "A", "phone": "4155550142", "next": target})
    assert r.headers["Location"].endswith(target)
    for bad in ("https://evil.example/x", "//evil.example/x", "/brokerage//evil.example", "/admin", "javascript:x"):
        r = client.post(NEW, data={"name": "B", "phone": fake_phone(len(contacts_of(broker)) + 50), "next": bad})
        assert r.status_code == 302 and r.headers["Location"].endswith(BASE), bad


# --- paste a list --------------------------------------------------------------------------------
def test_bulk_paste_mixed_lines(client, brk):
    broker = brk.member("broker")
    add(broker, "+14155550142", name="Already Here")
    brk.login(client, broker)
    text = "\n".join([
        "Ann Able, (415) 555-0143",
        "(415) 555-0144, Ben Baker",
        "Cat Cole\t415-555-0145",
        "415.555.0146\tDee Dunn",
        "",
        "   \t  ",
        "Dup Person, 415 555 0142",
        "Ann Again, 4155550143",
        '"Doe, Jane", 4155550147',
        "just a name",
        "4155550148",
        "<script>alert(1)</script>, nope",
        "Bad Phone, 555-0123",
        "12345, 4155550149",
    ])
    r = client.post(NEW, data={"mode": "bulk", "lines": text})
    assert r.status_code == 302 and r.headers["Location"].endswith(BASE)
    got = {c.name: c.phone_e164 for c in contacts_of(broker)}
    assert got == {"Already Here": "+14155550142", "Ann Able": "+14155550143", "Ben Baker": "+14155550144",
                   "Cat Cole": "+14155550145", "Dee Dunn": "+14155550146", "Doe, Jane": "+14155550147"}
    html = html_of(client.get(BASE))
    assert "Added 5 contacts. 2 already in your list." in html
    assert "Could not read 5 lines:" in html and "just a name" in html and "Bad Phone, 555-0123" in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html and "<script>alert" not in html


def test_bulk_all_duplicates(client, brk):
    broker = brk.member("broker")
    add(broker, "+14155550142", name="One")
    brk.login(client, broker)
    r = client.post(NEW, data={"mode": "bulk", "lines": "One again, 4155550142\nOne more, (415) 555-0142"})
    assert r.status_code == 302
    assert "No new contacts. 2 already in your list." in html_of(client.get(BASE))
    assert len(contacts_of(broker)) == 1


def test_bulk_all_bad_shows_the_lines_and_keeps_the_text(client, brk):
    broker = brk.member("broker")
    brk.login(client, broker)
    r = client.post(NEW, data={"mode": "bulk", "lines": "nope\n<b>still</b> nope, 123"})
    html = html_of(r)
    assert r.status_code == 400 and "None of these lines could be read" in html
    assert "<details class=\"brk-filters\" id=\"paste\" open>" in html
    assert "&lt;b&gt;still&lt;/b&gt; nope, 123" in html and "<b>still</b>" not in html
    assert contacts_of(broker) == []


@pytest.mark.parametrize("text, error", [("", "Paste at least one line"), ("  \n \t\n", "Paste at least one line"),
                                         ("a" * 100_001, "up to 500 lines")], ids=["empty", "blank", "huge"])
def test_bulk_empty_or_huge(client, brk, text, error):
    broker = brk.member("broker")
    brk.login(client, broker)
    r = client.post(NEW, data={"mode": "bulk", "lines": text})
    assert r.status_code == 400 and error in html_of(r) and contacts_of(broker) == []


def test_bulk_501_lines_refused_500_accepted(client, brk):
    broker = brk.member("broker")
    brk.login(client, broker)
    lines = [f"Person {i}, {fake_phone(i)}" for i in range(501)]
    r = client.post(NEW, data={"mode": "bulk", "lines": "\n".join(lines)})
    assert r.status_code == 400 and "Paste up to 500 lines" in html_of(r) and contacts_of(broker) == []
    r = client.post(NEW, data={"mode": "bulk", "lines": "\n\n".join(lines[:500])})  # blank lines do not count
    assert r.status_code == 302 and len(contacts_of(broker)) == 500
    assert "Added 500 contacts." in html_of(client.get(BASE))


def test_bulk_lists_at_most_ten_bad_lines(client, brk):
    broker = brk.member("broker")
    brk.login(client, broker)
    lines = ["Good One, 4155550142"] + [f"bad line {i}" for i in range(13)]
    client.post(NEW, data={"mode": "bulk", "lines": "\n".join(lines)})
    html = html_of(client.get(BASE))
    assert "Could not read 13 lines:" in html and "bad line 9" in html and "bad line 10" not in html
    assert "and 3 more" in html


@pytest.mark.parametrize("line, want", [
    ("Ann Able, (415) 555-0143", ("Ann Able", "+14155550143")),
    ("(415) 555-0143, Ann Able", ("Ann Able", "+14155550143")),
    ("Ann Able\t4155550143", ("Ann Able", "+14155550143")),
    ("4155550143\tAnn Able", ("Ann Able", "+14155550143")),
    ("Able, Ann, 4155550143", ("Able, Ann", "+14155550143")),
    ("  Ann  ,  +1 415 555 0143  ", ("Ann", "+14155550143")),
    ("Ann Able 4155550143", None),
    ("Ann Able, Acme", None),
    ("4155550143, 4155550144", None),
    ("x" * 121 + ", 4155550143", None),
    (",4155550143", None),
])
def test_parse_line(line, want):
    assert contacts_view._parse_line(line) == want


# --- edit and delete -----------------------------------------------------------------------------
def test_edit_contact(client, brk):
    broker = brk.member("broker")
    c = add(broker, "+14155550142", name="Edna Edit", company="Old Co", notes="old")
    add(broker, "+14155550143", name="Someone Else")
    brk.login(client, broker)
    html = html_of(client.get(f"{BASE}/{c.id}/edit"))
    assert 'value="Edna Edit"' in html and 'value="(415) 555-0142"' in html and "Old Co" in html
    assert 'href="tel:+14155550142"' in html and "sms:+14155550142" in html
    assert f'action="/brokerage/contacts/{c.id}/delete"' in html and 'data-confirm="' in html
    assert "Paste a list" not in html
    r = client.post(f"{BASE}/{c.id}/edit", data={"name": "Edna Edit", "phone": "4155550143"})
    assert r.status_code == 400 and "already saved as Someone Else" in html_of(r)
    r = client.post(f"{BASE}/{c.id}/edit", data={"name": "", "phone": "4155550142"})
    assert r.status_code == 400 and "Enter a name" in html_of(r)
    r = client.post(f"{BASE}/{c.id}/edit", data={"name": "Edna New", "phone": "415 555 0142", "company": "",
                                                 "notes": ""})
    assert r.status_code == 302 and r.headers["Location"].endswith(BASE)
    db.session.expire_all()
    c = db.session.get(Contact, c.id)
    assert (c.name, c.phone_e164, c.company, c.notes) == ("Edna New", "+14155550142", None, None)
    r = client.post(f"{BASE}/{c.id}/edit", data={"name": "Edna New", "phone": "4155550199"})
    assert r.status_code == 302 and db.session.get(Contact, c.id).phone_e164 == "+14155550199"


def test_edit_page_shows_member_pill(client, brk):
    broker = brk.member("broker")
    m = brk.member("seller", name="Hidden Seller Name")
    c = add(broker, m.phone_e164, name="Seller Friend")
    brk.login(client, broker)
    html = html_of(client.get(f"{BASE}/{c.id}/edit"))
    assert ">Member<" in html and "Hidden Seller Name" not in html


def test_delete_keeps_the_share(client, brk):
    broker, seller = brk.member("broker"), brk.member("seller")
    listing = brk.listing(seller)
    c = add(broker, brk.phone(), name="Gone Soon")
    share = Share(workspace_id=broker.workspace_id, listing_id=listing.id, from_id=broker.id, contact_id=c.id,
                  note="hi")
    db.session.add(share)
    db.session.commit()
    share_id, contact_id = share.id, c.id
    brk.login(client, broker)
    r = client.post(f"{BASE}/{contact_id}/delete")
    assert r.status_code == 302 and r.headers["Location"].endswith(BASE)
    db.session.expire_all()
    assert db.session.get(Contact, contact_id) is None
    kept = db.session.get(Share, share_id)
    assert kept is not None and kept.contact_id is None and kept.listing_id == listing.id
    assert "Deleted Gone Soon." in html_of(client.get(BASE))


def test_delete_needs_post(client, brk):
    broker = brk.member("broker")
    c = add(broker, brk.phone())
    brk.login(client, broker)
    assert client.get(f"{BASE}/{c.id}/delete").status_code == 405
    assert len(contacts_of(broker)) == 1
