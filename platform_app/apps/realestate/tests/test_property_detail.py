"""Property detail page and API (P4.4): deal calculator, map pin, shortlist status, notes."""
from platform_app.apps.realestate.detail import property_detail
from platform_app.apps.realestate.models.property import Property
from platform_app.core.testing import make_row


def _prop(**kw):
    kw.setdefault("name", "Detail Acreage (fake)")
    kw.setdefault("status", "watching")
    kw.setdefault("price", 100_000.0)
    kw.setdefault("acreage", 10.0)
    return make_row(Property, **kw)


def test_property_detail_deal_and_shortlist(app):
    import pytest
    a = _prop(name="A", price=100_000, acreage=10.0)   # 10k /acre
    _prop(name="B", price=200_000, acreage=10.0)       # 20k /acre -> median 15k
    d = property_detail(a)
    assert d["property"].id == a.id and d["on_shortlist"] is True
    assert d["deal"]["price_per_acre"] == 10_000.0
    assert d["median_ppa"] == 15_000.0
    assert d["deal"]["vs_median_pct"] == pytest.approx(-33.33, abs=0.1)
    assert d["deal"]["monthly_payment"] is not None


def test_passed_is_off_shortlist(app):
    p = _prop(status="passed")
    d = property_detail(p)
    assert d["on_shortlist"] is False


def test_map_point_when_coords_set(app):
    p = _prop(latitude=35.1, longitude=-92.2)
    d = property_detail(p)
    assert d["map_point"] == {"name": p.name, "lat": 35.1, "lon": -92.2}
    assert property_detail(_prop(name="NoPin", latitude=None, longitude=None))["map_point"] is None


def test_detail_page_shows_deal_status_notes(client, login, viewer):
    p = _prop(notes="Creek frontage", latitude=35.0, longitude=-92.0,
              down_payment_pct=20.0, loan_rate_pct=6.5, loan_term_years=30)
    login(viewer)
    r = client.get(f"/realestate/{p.id}")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert f'data-property-detail="{p.id}"' in html
    assert "data-detail-deal" in html and "Deal calculator" in html
    assert 'data-detail-status="watching"' in html and "data-on-shortlist" in html
    assert "Creek frontage" in html and "data-detail-notes" in html
    assert "/edit" not in html


def test_member_sees_edit_link(client, login, member):
    p = _prop()
    login(member)
    assert f'href="/realestate/{p.id}/edit"' in client.get(f"/realestate/{p.id}").get_data(as_text=True)


def test_home_links_to_detail(client, login, viewer):
    p = _prop(name="Link Parcel")
    login(viewer)
    html = client.get("/realestate/").get_data(as_text=True)
    assert f'href="/realestate/{p.id}"' in html


def test_other_workspace_is_404(client, login, viewer, make_workspace, scoped_token):
    other = make_workspace("other-ws")
    p = _prop(workspace_id=other.id, name="Theirs")
    login(viewer)
    assert client.get(f"/realestate/{p.id}").status_code == 404
    assert client.get(f"/api/v1/properties/{p.id}/detail",
                      headers=scoped_token(["properties:read"])).status_code == 404


def test_auth_required(client, login, make_user):
    p = _prop()
    r = client.get(f"/realestate/{p.id}")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert client.get(f"/api/v1/properties/{p.id}/detail").status_code == 401
    login(make_user("nobody@test.local", None))
    assert client.get(f"/realestate/{p.id}").status_code == 403


def test_disabled_app_detail_is_404(app_with):
    on = app_with("realestate")
    p = _prop()
    on.login(on.user("viewer-on@test.local", "viewer"))
    assert on.client.get(f"/realestate/{p.id}").status_code == 200
    off = app_with("demo")
    p2 = _prop(name="Off")
    off.login(off.user("owner-off@test.local", "owner"))
    assert off.client.get(f"/realestate/{p2.id}").status_code == 404
    assert off.client.get(f"/api/v1/properties/{p2.id}/detail").status_code == 404


def test_api_detail_with_scoped_token(client, scoped_token):
    p = _prop(notes="API note", latitude=34.0, longitude=-91.0)
    r = client.get(f"/api/v1/properties/{p.id}/detail",
                   headers=scoped_token(["properties:read"], ceiling="viewer"))
    assert r.status_code == 200, r.json
    j = r.json
    assert j["property"]["id"] == p.id and j["on_shortlist"] is True
    assert j["deal"]["price_per_acre"] == 10_000.0
    assert j["map_point"]["lat"] == 34.0 and j["property"]["notes"] == "API note"


def test_api_detail_needs_properties_read(client, scoped_token):
    p = _prop()
    url = f"/api/v1/properties/{p.id}/detail"
    assert client.get(url, headers=scoped_token(["holdings:read"])).status_code == 403
    assert client.get(url, headers=scoped_token(["properties:read"])).status_code == 200

def test_detail_rejects_non_http_listing_url(client, login, viewer):
    """Only http(s) listing URLs become hrefs (same guard as the home page)."""
    bad = _prop(listing_url="javascript:alert(1)")
    also = _prop(name="Bare host", listing_url="example.com")
    ok = _prop(name="Safe listing", listing_url="https://example.com/lot")
    login(viewer)
    bad_html = client.get(f"/realestate/{bad.id}").get_data(as_text=True)
    assert "javascript:alert(1)" not in bad_html
    assert 'href="javascript:' not in bad_html
    also_html = client.get(f"/realestate/{also.id}").get_data(as_text=True)
    assert 'href="example.com"' not in also_html
    ok_html = client.get(f"/realestate/{ok.id}").get_data(as_text=True)
    assert 'href="https://example.com/lot"' in ok_html and 'rel="noopener noreferrer"' in ok_html

