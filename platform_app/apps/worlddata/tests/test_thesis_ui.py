"""Thesis list, detail, API and multi-macro seed (W1.3 / W2.2)."""
from platform_app.apps.worlddata.models.claim import Claim
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.apps.worlddata.seed_data import (
    BTC_CLAIMS,
    BTC_THESIS,
    OIL_CLAIMS,
    OIL_THESIS,
    RATES_CLAIMS,
    RATES_THESIS,
    SEEDED_THESES,
    SHIPPING_CLAIMS,
    SHIPPING_THESIS,
)
from platform_app.core.testing import make_row


def test_seed_oil_thesis_once(app, db):
    """Oil seed stays idempotent; multi-macro seed adds sibling theses once each."""
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    seed()
    db.session.commit()
    theses = db.session.execute(db.select(Thesis)).scalars().all()
    from platform_app.apps.worlddata.seed_data import DEMO_RESEARCH_THESES
    # test-change: demo seed now also loads USD/MXN and agriculture research projects.
    assert len(theses) == len(SEEDED_THESES) + len(DEMO_RESEARCH_THESES)
    oil = next(t for t in theses if t.title == OIL_THESIS["title"])
    assert oil.domain == "oil_energy" and oil.status == "active"
    claims = db.session.execute(db.select(Claim).where(Claim.thesis_id == oil.id)).scalars().all()
    assert len(claims) == len(OIL_CLAIMS)
    assert sum(1 for c in claims if c.kind == "claim") == 4
    assert sum(1 for c in claims if c.kind == "falsifier") == 6


def test_seed_four_macro_domains(app, db):
    """W2.2: seed creates oil, rates, crypto, shipping once each; domain set is stable."""
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    seed()
    db.session.commit()
    theses = db.session.execute(db.select(Thesis)).scalars().all()
    # test-change: demo seed adds fx and agriculture projects beside the original four.
    assert len(theses) == 6
    by_domain = {t.domain: t for t in theses}
    assert set(by_domain) == {"oil_energy", "rates", "crypto", "shipping", "fx", "agriculture"}
    assert by_domain["rates"].title == RATES_THESIS["title"]
    assert by_domain["crypto"].title == BTC_THESIS["title"]
    assert by_domain["shipping"].title == SHIPPING_THESIS["title"]
    rates_claims = db.session.execute(
        db.select(Claim).where(Claim.thesis_id == by_domain["rates"].id)).scalars().all()
    assert len(rates_claims) == len(RATES_CLAIMS)
    btc_claims = db.session.execute(
        db.select(Claim).where(Claim.thesis_id == by_domain["crypto"].id)).scalars().all()
    assert len(btc_claims) == len(BTC_CLAIMS)
    ship_claims = db.session.execute(
        db.select(Claim).where(Claim.thesis_id == by_domain["shipping"].id)).scalars().all()
    assert len(ship_claims) == len(SHIPPING_CLAIMS)
    assert sum(1 for c in ship_claims if c.kind == "claim") == 5
    assert sum(1 for c in ship_claims if c.kind == "falsifier") == 5


def test_list_and_detail_pages(client, login, viewer, db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    login(viewer)
    home = client.get("/worlddata/").get_data(as_text=True)
    assert 'data-app-home="worlddata"' in home and 'data-thesis-list' in home
    assert OIL_THESIS["title"] in home
    assert RATES_THESIS["title"] in home
    assert BTC_THESIS["title"] in home
    assert SHIPPING_THESIS["title"] in home
    thesis = db.session.execute(
        db.select(Thesis).where(Thesis.title == OIL_THESIS["title"])).scalar_one()
    html = client.get(f"/worlddata/theses/{thesis.id}").get_data(as_text=True)
    assert f'data-thesis-detail="{thesis.id}"' in html
    assert "data-detail-claims" in html and "data-detail-falsifiers" in html
    assert html.count('data-kind="claim"') == 4
    assert html.count('data-kind="falsifier"') == 6
    assert "/edit" not in html  # viewer


def test_filter_by_status_and_domain(client, login, viewer):
    make_row(Thesis, title="Other domain", status="watching", domain="metals")
    oil = make_row(Thesis, title="Oil filter", status="active", domain="oil_energy")
    login(viewer)
    html = client.get("/worlddata/?status=active&domain=oil_energy").get_data(as_text=True)
    assert "Oil filter" in html and "Other domain" not in html
    assert f'href="/worlddata/theses/{oil.id}"' in html


def test_filter_seeded_macro_domains(client, login, viewer, db):
    """Domain filter works for rates, crypto, and shipping after multi-macro seed."""
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    login(viewer)
    for domain, title in (
        ("rates", RATES_THESIS["title"]),
        ("crypto", BTC_THESIS["title"]),
        ("shipping", SHIPPING_THESIS["title"]),
        ("oil_energy", OIL_THESIS["title"]),
    ):
        html = client.get(f"/worlddata/?domain={domain}").get_data(as_text=True)
        board = html.split('data-macro-board', 1)[1]
        # test-change: dashboard coverage sits outside the board and may name other theses.
        assert title in board
        # Sibling macros stay out of a single-domain filter.
        for other_title in (
            OIL_THESIS["title"], RATES_THESIS["title"],
            BTC_THESIS["title"], SHIPPING_THESIS["title"],
        ):
            if other_title != title:
                assert other_title not in board


def test_member_sees_write_controls(client, login, member):
    login(member)
    t = make_row(Thesis, title="Member thesis", status="active", domain="oil_energy")
    html = client.get(f"/worlddata/theses/{t.id}").get_data(as_text=True)
    assert f'href="/worlddata/theses/{t.id}/edit"' in html
    assert 'data-create-form="claim"' in html


def test_other_workspace_thesis_404(client, login, viewer, make_workspace, scoped_token):
    other = make_workspace("other-wd")
    t = make_row(Thesis, title="Theirs", workspace_id=other.id)
    login(viewer)
    assert client.get(f"/worlddata/theses/{t.id}").status_code == 404
    assert client.get(f"/api/v1/theses/{t.id}/detail",
                      headers=scoped_token(["worlddata:read"])).status_code == 404


def test_api_list_detail_and_scopes(client, scoped_token, db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    hr = scoped_token(["worlddata:read"], ceiling="viewer")
    r = client.get("/api/v1/theses", headers=hr)
    assert r.status_code == 200 and any(t["title"] == OIL_THESIS["title"] for t in r.json)
    assert len(r.json) >= 4
    thesis_id = next(t["id"] for t in r.json if t["title"] == OIL_THESIS["title"])
    d = client.get(f"/api/v1/theses/{thesis_id}/detail", headers=hr)
    assert d.status_code == 200
    assert len(d.json["claims"]) == 4 and len(d.json["falsifiers"]) == 6
    assert client.get("/api/v1/theses", headers=scoped_token(["commodities:read"])).status_code == 403
    hw = scoped_token(["worlddata:write"], ceiling="member")
    created = client.post("/api/v1/theses", json={
        "title": "API thesis", "status": "watching", "domain": "oil_energy"}, headers=hw)
    assert created.status_code == 201, created.json
    claim = client.post("/api/v1/claims", json={
        "thesis_id": created.json["id"], "text": "A claim", "kind": "claim",
        "expected_effect": "support"}, headers=hw)
    assert claim.status_code == 201, claim.json


def test_disabled_app_routes_404(app_with):
    on = app_with("worlddata")
    t = make_row(Thesis, title="On")
    on.login(on.user("v@test.local", "viewer"))
    assert on.client.get(f"/worlddata/theses/{t.id}").status_code == 200
    off = app_with("demo")
    t2 = make_row(Thesis, title="Off")
    off.login(off.user("o@test.local", "owner"))
    assert off.client.get(f"/worlddata/theses/{t2.id}").status_code == 404


def test_detail_jump_nav_and_claim_anchors(client, login, viewer, db):
    """W2 depth: oil thesis detail has jump links, claim anchors, evidence claim jumps."""
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    thesis = db.session.execute(
        db.select(Thesis).where(Thesis.title == OIL_THESIS["title"])).scalar_one()
    login(viewer)
    html = client.get(f"/worlddata/theses/{thesis.id}").get_data(as_text=True)
    assert 'data-thesis-jump' in html
    for section in ("claims", "falsifiers", "series", "evidence"):
        assert f'data-jump="{section}"' in html
        assert f'id="{section}"' in html
    assert html.count('id="claim-') == len(OIL_CLAIMS)
    assert 'data-effect="support"' in html
    assert 'data-effect="weaken"' in html
    assert 'data-evidence-stance-counts' in html
    assert 'data-stance-count="support"' in html
    assert 'data-stance-count="weaken"' in html
    assert 'data-stance-badge="support"' in html
    assert 'data-stance-badge="weaken"' in html
    # Seeded evidence notes point at claims; jump links use claim text, not bare #id
    assert 'data-claim-jump=' in html
    assert "claim #" not in html
    assert "Scarcity and value edge" in html or "Global inventories rebuild" in html
