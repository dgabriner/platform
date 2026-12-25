"""Related-thesis edges on thesis detail (W2.3)."""
import pytest
from sqlalchemy.exc import IntegrityError

from platform_app.apps.worlddata.models.related_thesis import RELATED_THESIS_ROLES, RelatedThesis
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.apps.worlddata.seed_data import (
    BTC_THESIS,
    OIL_THESIS,
    RATES_THESIS,
    RELATED_EDGES,
    SHIPPING_THESIS,
)
from platform_app.core.testing import make_row


def test_seed_creates_related_edges_idempotent(app, db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    seed()
    db.session.commit()
    edges = db.session.execute(db.select(RelatedThesis)).scalars().all()
    from platform_app.apps.worlddata.seed_data import DEMO_RELATED_EDGES
    # test-change: demo seed adds related edges for fx and agriculture projects.
    assert len(edges) == len(RELATED_EDGES) + len(DEMO_RELATED_EDGES)
    by_domain = {
        t.domain: t
        for t in db.session.execute(db.select(Thesis)).scalars().all()
    }
    pairs = {(e.from_thesis.domain, e.to_thesis.domain, e.role) for e in edges}
    expected = {(frm, to, role) for frm, to, role, _ in RELATED_EDGES}
    expected |= {(frm, to, role) for frm, to, role, _ in DEMO_RELATED_EDGES}
    assert pairs == expected
    # Every seeded domain appears on at least one edge.
    assert {"oil_energy", "rates", "crypto", "shipping"} <= {
        e.from_thesis.domain for e in edges
    } | {e.to_thesis.domain for e in edges}
    assert by_domain["shipping"].title == SHIPPING_THESIS["title"]


def test_detail_shows_related_titles_and_roles(client, login, viewer, db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    oil = db.session.execute(
        db.select(Thesis).where(Thesis.title == OIL_THESIS["title"])).scalar_one()
    login(viewer)
    html = client.get(f"/worlddata/theses/{oil.id}").get_data(as_text=True)
    assert 'data-detail-related' in html
    assert 'data-jump="related"' in html
    assert html.count('data-row="related-thesis"') >= 2
    assert RATES_THESIS["title"] in html or SHIPPING_THESIS["title"] in html
    assert 'data-related-role="drives"' in html or 'data-related-role="correlates"' in html
    assert 'data-create-form="related-thesis"' not in html  # viewer


def test_shipping_detail_shows_oil_driven_by(client, login, viewer, db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    ship = db.session.execute(
        db.select(Thesis).where(Thesis.title == SHIPPING_THESIS["title"])).scalar_one()
    login(viewer)
    html = client.get(f"/worlddata/theses/{ship.id}").get_data(as_text=True)
    assert OIL_THESIS["title"] in html
    assert 'data-related-role="driven_by"' in html
    assert RATES_THESIS["title"] in html
    assert 'data-related-role="drives"' in html
    assert BTC_THESIS["title"] in html


def test_related_workspace_isolation(client, login, viewer, make_workspace, scoped_token, db):
    other = make_workspace("other-wd-rel")
    theirs_a = make_row(Thesis, title="Theirs A", workspace_id=other.id, domain="oil_energy")
    theirs_b = make_row(Thesis, title="Theirs B", workspace_id=other.id, domain="rates")
    edge = make_row(
        RelatedThesis, from_thesis_id=theirs_a.id, to_thesis_id=theirs_b.id,
        role="correlates", workspace_id=other.id)
    login(viewer)
    assert client.get(f"/worlddata/theses/{theirs_a.id}").status_code == 404
    assert client.get(f"/api/v1/theses/{theirs_a.id}/detail",
                      headers=scoped_token(["worlddata:read"])).status_code == 404
    ours = make_row(Thesis, title="Ours oil", domain="oil_energy")
    assert db.session.execute(
        RelatedThesis.scoped().where(RelatedThesis.from_thesis_id == ours.id)
    ).scalars().all() == []
    assert db.session.execute(
        RelatedThesis.scoped().where(RelatedThesis.id == edge.id)
    ).scalars().first() is None


def test_unique_from_to_per_workspace(app, db):
    a = make_row(Thesis, title="Unique A", domain="oil_energy")
    b = make_row(Thesis, title="Unique B", domain="rates")
    make_row(RelatedThesis, from_thesis_id=a.id, to_thesis_id=b.id, role="drives")
    db.session.commit()
    dup = RelatedThesis(
        workspace_id=a.workspace_id, from_thesis_id=a.id, to_thesis_id=b.id,
        role="correlates")
    db.session.add(dup)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_invalid_role_rejected(app, db):
    a = make_row(Thesis, title="Role A", domain="oil_energy")
    b = make_row(Thesis, title="Role B", domain="rates")
    with pytest.raises(ValueError, match="invalid related-thesis role"):
        RelatedThesis(
            workspace_id=a.workspace_id, from_thesis_id=a.id, to_thesis_id=b.id,
            role="not_a_role")
    assert "drives" in RELATED_THESIS_ROLES


def test_member_add_and_remove_related(client, login, member, db):
    a = make_row(Thesis, title="Member from", domain="oil_energy")
    b = make_row(Thesis, title="Member to", domain="crypto")
    login(member)
    html = client.get(f"/worlddata/theses/{a.id}").get_data(as_text=True)
    assert 'data-create-form="related-thesis"' in html
    resp = client.post(
        f"/worlddata/theses/{a.id}/related",
        data={"to_thesis_id": str(b.id), "role": "hedges", "note": "demo hedge"},
        follow_redirects=True)
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Member to" in body
    assert 'data-related-role="hedges"' in body
    edge = db.session.execute(
        db.select(RelatedThesis).where(
            RelatedThesis.from_thesis_id == a.id,
            RelatedThesis.to_thesis_id == b.id)).scalar_one()
    resp = client.post(
        f"/worlddata/related/{edge.id}/delete", follow_redirects=True)
    assert resp.status_code == 200
    assert db.session.execute(
        db.select(RelatedThesis).where(RelatedThesis.id == edge.id)).scalar() is None


def test_form_rejects_invalid_role(client, login, member):
    a = make_row(Thesis, title="Bad role from", domain="oil_energy")
    b = make_row(Thesis, title="Bad role to", domain="rates")
    login(member)
    resp = client.post(
        f"/worlddata/theses/{a.id}/related",
        data={"to_thesis_id": str(b.id), "role": "bogus"},
        follow_redirects=True)
    assert resp.status_code == 200
    assert b"invalid role" in resp.data.lower() or b"Related theses" in resp.data
    from platform_app.core.extensions import db
    assert db.session.execute(
        db.select(RelatedThesis).where(RelatedThesis.from_thesis_id == a.id)
    ).scalars().first() is None


def test_api_detail_includes_related(client, scoped_token, db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    oil = db.session.execute(
        db.select(Thesis).where(Thesis.title == OIL_THESIS["title"])).scalar_one()
    detail = client.get(
        f"/api/v1/theses/{oil.id}/detail",
        headers=scoped_token(["worlddata:read"]))
    assert detail.status_code == 200
    related = detail.json["related"]
    assert len(related) >= 2
    assert all("role" in r and "to_thesis_id" in r for r in related)
    titles = {r.get("to_title") for r in related}
    assert titles & {RATES_THESIS["title"], SHIPPING_THESIS["title"], BTC_THESIS["title"]}
