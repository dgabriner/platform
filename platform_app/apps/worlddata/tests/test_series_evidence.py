"""Series links and evidence notes on thesis detail (W1.4)."""
from platform_app.apps.worlddata.models.evidence import Evidence
from platform_app.apps.worlddata.models.series_link import SeriesLink
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.apps.worlddata.seed_data import OIL_EVIDENCE, OIL_THESIS
from platform_app.core.data.fake_seed import ensure_fake_series, fake_series_by_key
from platform_app.core.testing import make_row


def test_seed_links_fake_crude_and_evidence(app, db):
    ensure_fake_series(commit=True)
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    seed()
    db.session.commit()
    thesis = db.session.execute(
        db.select(Thesis).where(Thesis.title == OIL_THESIS["title"])).scalar_one()
    links = db.session.execute(
        db.select(SeriesLink).where(SeriesLink.thesis_id == thesis.id)).scalars().all()
    fake = fake_series_by_key()
    crude_id = fake["FAKE-CRUDE-DEMO"].id
    energy_id = fake["FAKE-ENERGY-DEMO"].id
    series_ids = {ln.series_id for ln in links}
    assert crude_id in series_ids and energy_id in series_ids
    roles = {(ln.series_id, ln.role, ln.claim_id is not None) for ln in links}
    assert (crude_id, "support", False) in roles
    assert (energy_id, "context", False) in roles
    assert (crude_id, "support", True) in roles  # claim-level volatility link
    notes = db.session.execute(
        db.select(Evidence).where(Evidence.thesis_id == thesis.id)).scalars().all()
    assert len(notes) == len(OIL_EVIDENCE)
    assert {n.stance for n in notes} == {"support", "weaken"}


def test_detail_shows_series_and_evidence(client, login, viewer, db):
    ensure_fake_series(commit=True)
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    thesis = db.session.execute(
        db.select(Thesis).where(Thesis.title == OIL_THESIS["title"])).scalar_one()
    login(viewer)
    html = client.get(f"/worlddata/theses/{thesis.id}").get_data(as_text=True)
    assert 'data-detail-series-links' in html and 'data-detail-evidence' in html
    assert "fake:FAKE-CRUDE-DEMO" in html and "fake:FAKE-ENERGY-DEMO" in html
    assert html.count('data-row="series-link"') >= 2
    assert html.count('data-row="evidence"') == len(OIL_EVIDENCE)
    assert 'data-create-form="series-link"' not in html  # viewer


def test_member_create_series_link_and_evidence_api(client, scoped_token, db):
    ensure_fake_series(commit=True)
    crude = fake_series_by_key()["FAKE-CRUDE-DEMO"]
    thesis = make_row(Thesis, title="API series thesis", status="active", domain="oil_energy")
    hw = scoped_token(["worlddata:write"], ceiling="member")
    hr = scoped_token(["worlddata:read"], ceiling="viewer")
    link = client.post("/api/v1/series-links", json={
        "thesis_id": thesis.id, "series_id": crude.id, "role": "weaken"}, headers=hw)
    assert link.status_code == 201, link.json
    note = client.post("/api/v1/evidence", json={
        "thesis_id": thesis.id, "title": "API note", "stance": "support",
        "source_type": "manual", "body": "Body"}, headers=hw)
    assert note.status_code == 201, note.json
    detail = client.get(f"/api/v1/theses/{thesis.id}/detail", headers=hr)
    assert detail.status_code == 200
    assert any(l["series_id"] == crude.id for l in detail.json["series_links"])
    assert any(e["title"] == "API note" for e in detail.json["evidence"])
    assert client.post("/api/v1/series-links", json={
        "thesis_id": thesis.id, "series_id": crude.id, "role": "context"},
        headers=scoped_token(["commodities:write"])).status_code == 403


def test_series_link_isolation(client, login, viewer, make_workspace, scoped_token):
    ensure_fake_series(commit=True)
    other = make_workspace("other-wd-se")
    crude = fake_series_by_key()["FAKE-CRUDE-DEMO"]
    theirs_t = make_row(Thesis, title="Theirs SE", workspace_id=other.id)
    theirs_l = make_row(SeriesLink, thesis_id=theirs_t.id, series_id=crude.id, role="context",
                        workspace_id=other.id)
    login(viewer)
    assert client.get(f"/worlddata/theses/{theirs_t.id}").status_code == 404
    assert client.get(f"/api/v1/series-links/{theirs_l.id}",
                      headers=scoped_token(["worlddata:read"])).status_code == 404


def test_missing_eia_fred_not_required(app, db):
    """Seed does not invent EIA series or FRED oil observations."""
    ensure_fake_series(commit=True)
    from platform_app.apps.worlddata import seed
    from platform_app.core.data.observations import latest_date
    from platform_app.core.models import Observation, Series
    seed()
    db.session.commit()
    eia = db.session.execute(db.select(Series).filter_by(source="eia")).scalars().all()
    fred_oil = db.session.execute(
        db.select(Series).where(Series.source == "fred",
                                Series.external_id.in_(["DCOILBRENTEU", "DCOILWTICO"]))
    ).scalars().all()
    assert eia == []
    assert {s.external_id for s in fred_oil} == {"DCOILBRENTEU", "DCOILWTICO"}
    for s in fred_oil:
        assert not (s.meta or {}).get("example")
        assert latest_date(s.id) is None
        assert db.session.execute(
            db.select(db.func.count(Observation.id)).filter_by(series_id=s.id)).scalar() == 0
    thesis = db.session.execute(
        db.select(Thesis).where(Thesis.title == OIL_THESIS["title"])).scalar_one()
    assert db.session.execute(
        db.select(SeriesLink).where(SeriesLink.thesis_id == thesis.id)).scalars().first()


def test_detail_rejects_non_http_evidence_url(client, login, viewer):
    """Evidence url becomes an href only for http(s), same guard as realestate listing_url."""
    thesis = make_row(Thesis, title="URL guard thesis", status="active", domain="oil_energy")
    make_row(Evidence, thesis_id=thesis.id, title="Bad js", source_type="manual", stance="neutral",
             url="javascript:alert(1)")
    make_row(Evidence, thesis_id=thesis.id, title="Bare host", source_type="manual", stance="neutral",
             url="example.com")
    make_row(Evidence, thesis_id=thesis.id, title="Safe link", source_type="manual", stance="support",
             url="https://example.com/lot")
    login(viewer)
    html = client.get(f"/worlddata/theses/{thesis.id}").get_data(as_text=True)
    assert 'href="javascript:alert(1)"' not in html
    assert 'href="example.com"' not in html
    assert 'href="https://example.com/lot"' in html
    assert 'rel="noopener noreferrer"' in html
    assert "javascript:alert(1)" not in html  # do not echo dangerous scheme as text link either via href

def test_seed_shipping_links_crude_when_present(app, db):
    """W2.2: shipping thesis shares oil-linked fake crude when series exist."""
    ensure_fake_series(commit=True)
    from platform_app.apps.worlddata import seed
    from platform_app.apps.worlddata.seed_data import SHIPPING_THESIS
    seed()
    db.session.commit()
    thesis = db.session.execute(
        db.select(Thesis).where(Thesis.title == SHIPPING_THESIS["title"])).scalar_one()
    links = db.session.execute(
        db.select(SeriesLink).where(SeriesLink.thesis_id == thesis.id)).scalars().all()
    crude_id = fake_series_by_key()["FAKE-CRUDE-DEMO"].id
    assert any(ln.series_id == crude_id for ln in links)

