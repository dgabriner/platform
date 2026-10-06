"""World Data models (W1.2): workspace isolation for theses, claims, series links, evidence."""
from datetime import datetime, timezone

from platform_app.apps.worlddata.models.claim import Claim
from platform_app.apps.worlddata.models.evidence import Evidence
from platform_app.apps.worlddata.models.series_link import SeriesLink
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.core.data.fake_seed import ensure_fake_series, fake_series_by_key
from platform_app.core.extensions import db
from platform_app.core.testing import make_row


def test_thesis_claim_evidence_roundtrip(app):
    thesis = make_row(Thesis, title="Oil tighter (test)", status="active", domain="oil_energy",
                      summary="Test summary")
    claim = make_row(Claim, thesis_id=thesis.id, text="Volatility rises", kind="claim",
                     expected_effect="support", sort_order=1)
    falsifier = make_row(Claim, thesis_id=thesis.id, text="Inventories rebuild", kind="falsifier",
                         expected_effect="weaken", sort_order=2)
    note = make_row(Evidence, thesis_id=thesis.id, claim_id=claim.id, source_type="manual",
                    title="Manual note", body="Body", stance="support",
                    observed_at=datetime.now(timezone.utc).replace(tzinfo=None))
    assert thesis.id and claim.thesis_id == thesis.id and falsifier.kind == "falsifier"
    assert note.claim_id == claim.id
    assert claim in thesis.claims and note in thesis.evidence


def test_series_link_to_core_series(app):
    ensure_fake_series()
    series = next(iter(fake_series_by_key().values()))
    thesis = make_row(Thesis, title="Link test", status="watching")
    link = make_row(SeriesLink, thesis_id=thesis.id, series_id=series.id, role="context")
    assert link.series_id == series.id and link in thesis.series_links


def test_workspace_isolation_thesis_and_children(app, make_workspace):
    """Another workspace's thesis and children are invisible via scoped queries."""
    other = make_workspace("other-wd")
    mine = make_row(Thesis, title="Mine", status="active")
    theirs = make_row(Thesis, title="Theirs", status="active", workspace_id=other.id)
    make_row(Claim, thesis_id=mine.id, text="Mine claim", kind="claim", expected_effect="watch")
    make_row(Claim, thesis_id=theirs.id, text="Their claim", kind="claim", expected_effect="watch",
             workspace_id=other.id)
    make_row(Evidence, thesis_id=mine.id, title="Mine evidence", source_type="manual", stance="neutral")
    make_row(Evidence, thesis_id=theirs.id, title="Their evidence", source_type="manual",
             stance="neutral", workspace_id=other.id)

    # without request context, filter by workspace_id the same way detail builders do
    mine_theses = db.session.execute(
        db.select(Thesis).where(Thesis.workspace_id == mine.workspace_id)).scalars().all()
    assert {t.title for t in mine_theses} == {"Mine"}
    theirs_theses = db.session.execute(
        db.select(Thesis).where(Thesis.workspace_id == other.id)).scalars().all()
    assert {t.title for t in theirs_theses} == {"Theirs"}

    mine_claims = db.session.execute(
        db.select(Claim).where(Claim.workspace_id == mine.workspace_id)).scalars().all()
    assert [c.text for c in mine_claims] == ["Mine claim"]
    mine_ev = db.session.execute(
        db.select(Evidence).where(Evidence.workspace_id == mine.workspace_id)).scalars().all()
    assert [e.title for e in mine_ev] == ["Mine evidence"]


def test_scoped_hides_other_workspace(client, login, viewer, make_workspace):
    """Thesis.get_scoped_or_404 404s for another workspace's row (request context)."""
    from werkzeug.exceptions import NotFound
    other = make_workspace("other-wd-2")
    theirs = make_row(Thesis, title="Secret thesis", workspace_id=other.id)
    login(viewer)
    mine = make_row(Thesis, title="Visible thesis")
    with client:
        client.get("/worlddata/")
        assert Thesis.get_scoped_or_404(mine.id, "Thesis not found").id == mine.id
        try:
            Thesis.get_scoped_or_404(theirs.id, "Thesis not found")
            raised = False
        except NotFound:
            raised = True
        assert raised
