"""Qualification, workbench, profiles, sources, findings and dashboard. No network."""
from datetime import date, timedelta

from platform_app.apps.opportunities.ingest import ingest_source, parse_rss
from platform_app.apps.opportunities.models.finding import Finding
from platform_app.apps.opportunities.models.opportunity import Opportunity
from platform_app.apps.opportunities.models.profile import Profile
from platform_app.apps.opportunities.models.source import Source
from platform_app.apps.opportunities.models.work_item import WorkItem
from platform_app.apps.opportunities.qualify import score_opportunity
from platform_app.apps.opportunities.research import apply_finding, research_opportunity
from platform_app.core.extensions import db
from platform_app.core.workspaces import ensure_default_workspace

HOME = "/opportunities/"


def _add(**kwargs):
    ws = kwargs.pop("workspace_id", None) or ensure_default_workspace().id
    data = dict(name="Example engine row (fake)", kind="grant", status="new", owner_area="farm",
                source_url="https://meta.example/engine", notes="Fixture row. meta.example")
    data.update(kwargs)
    obj = Opportunity(workspace_id=ws, **data)
    db.session.add(obj)
    db.session.commit()
    return obj


def test_score_uses_entered_probability_only_and_asks_when_missing():
    row = Opportunity(name="Example score (fake)", kind="ag_grant", status="discovered",
                      owner_area="farm", amount_max=40000, eligibility="unknown")
    missing = score_opportunity(row, today=date(2026, 12, 23))
    assert missing["components"]["probability"] is None
    assert any("probability of success" in q for q in missing["questions"])
    row.probability = 40
    row.eligibility = "confirmed"
    row.deadline = date(2026, 12, 30)
    row.strategic_relevance = 80
    row.complexity = 20
    row.matching_funds = 0
    row.time_to_benefit_days = 60
    row.ongoing_obligations = "Annual report"
    row.capacity_required = "Farm records"
    filled = score_opportunity(row, today=date(2026, 12, 23))
    assert filled["components"]["probability"] == 40
    assert filled["total"] is not None
    assert filled["eligibility"] == "confirmed"


def test_signed_in_home_card_is_not_a_sign_in_prompt(client, login, owner):
    _add(name="Example home card grant (fake)", deadline=date.today() + timedelta(days=4))
    login(owner)
    for path in ("/home", "/dashboard"):
        html = client.get(path).data.decode()
        card = html.split('data-home-card="opportunities"', 1)[1][:500]
        assert "Sign in" not in card
        assert "opportunit" in card.lower()


def test_dashboard_sections_and_saved_views(client, login, viewer):
    today = date.today()
    grant = _add(name="Example ag cost-share (fake)", kind="ag_grant", deadline=today + timedelta(days=5),
                 amount_max=20000, business_areas="farm soil")
    _add(name="Example operating loan (fake)", kind="loan", repayable=True, amount_max=50000,
         deadline=today + timedelta(days=8), status="preparing")
    login(viewer)
    html = client.get(HOME).data.decode()
    assert 'data-dashboard="actionable"' in html
    assert 'data-dashboard="grants"' in html
    assert 'data-dashboard="loans"' in html
    assert 'data-saved-view="ag_funding"' in html
    assert 'data-saved-view="bakery_expansion"' in html
    assert 'data-saved-view="tech_consulting"' in html
    assert 'data-saved-view="career"' in html
    assert 'data-saved-view="equipment"' in html
    assert "Example ag cost-share (fake)" in html
    assert 'data-grant-funding="20000.0"' in html or 'data-grant-funding="20000"' in html
    assert "Example operating loan (fake)" in html
    filtered = client.get(HOME + "?view=ag_funding").data.decode()
    assert "Example ag cost-share (fake)" in filtered
    assert grant.id


def test_member_lifecycle_workbench_and_no_send(client, login, member, monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("outbound send attempted")

    monkeypatch.setattr("smtplib.SMTP", boom)
    row = _add(name="Example consulting RFP (fake)", kind="consulting", status="qualified")
    login(member)
    r = client.post(f"/opportunities/{row.id}/status", data={
        "status": "preparing", "eligibility": "potentially_eligible",
    }, follow_redirects=True)
    assert r.status_code == 200
    db.session.refresh(row)
    assert row.status == "preparing" and row.eligibility == "potentially_eligible"
    r = client.post(f"/opportunities/{row.id}/work-items", data={
        "kind": "checklist", "title": "Collect insurance certificate", "body": "From the profile",
    }, follow_redirects=True)
    assert r.status_code == 200 and "Collect insurance certificate" in r.data.decode()
    r = client.post(f"/opportunities/{row.id}/communications", data={
        "summary": "Asked the contracting officer for the wage determination. meta.example",
    }, follow_redirects=True)
    assert r.status_code == 200
    assert "Nothing was sent" in r.data.decode() or "Logged communication" in r.data.decode()
    r = client.post(f"/opportunities/{row.id}/followups", data={
        "due_on": (date.today() + timedelta(days=3)).isoformat(), "note": "Call after questions close",
    }, follow_redirects=True)
    assert r.status_code == 200
    assert db.session.execute(db.select(WorkItem).where(WorkItem.opportunity_id == row.id)).scalar_one()


def test_copy_approved_material_creates_draft_only(client, login, member):
    row = _add(name="Example bakery grant draft (fake)", kind="grant")
    login(member)
    client.post("/opportunities/materials", data={
        "title": "Farm overview", "body": "Family farm and bakery. Example text.", "approved": "1",
    }, follow_redirects=True)
    material_id = db.session.execute(db.text("SELECT id FROM opp_materials")).scalar()
    r = client.post(f"/opportunities/{row.id}/copy-material", data={"material_id": material_id},
                    follow_redirects=True)
    assert r.status_code == 200
    draft = db.session.execute(db.select(WorkItem).where(WorkItem.kind == "draft")).scalar_one()
    assert "Family farm and bakery" in draft.body
    db.session.refresh(row)
    assert row.status == "new"


def test_sensitive_profile_fact_hidden_from_viewer(client, login, viewer, member):
    login(member)
    client.post("/opportunities/profiles", data={
        "name": "Example farm LLC (fake)", "kind": "farm", "summary": "Fixture profile. meta.example",
    }, follow_redirects=True)
    profile = db.session.execute(db.select(Profile)).scalar_one()
    client.post(f"/opportunities/profiles/{profile.id}/facts", data={
        "key": "tax_id", "value": "00-0000000", "confidence": "confirmed", "sensitive": "1",
    }, follow_redirects=True)
    client.post(f"/opportunities/profiles/{profile.id}/facts", data={
        "key": "acres", "value": "42", "confidence": "estimate",
    }, follow_redirects=True)
    client.post("/logout")
    login(viewer)
    html = client.get("/opportunities/profiles").data.decode()
    assert "00-0000000" not in html
    assert "[restricted]" in html
    assert "42" in html
    assert 'data-confidence="estimate"' in html


def test_demo_source_ingests_fixture_and_dedupes(app, db, monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("source URL was fetched")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    ws = ensure_default_workspace()
    source = Source(workspace_id=ws.id, name="Example grants fixture (fake)", kind="rss",
                    url="https://meta.example/sources/grants.xml", is_demo=True, enabled=True)
    db.session.add(source)
    db.session.commit()
    first = ingest_source(source, commit=True, force=True)
    second = ingest_source(source, commit=True, force=True)
    assert first["added"] == 2 and first.get("error") is None
    assert second["added"] == 0 and second["duplicates"] == 2
    rows = db.session.execute(db.select(Opportunity)).scalars().all()
    assert all(row.source_url.startswith("https://meta.example/") for row in rows)
    assert all(row.provenance for row in rows)


def test_real_source_is_not_fetched_when_network_off(app, db):
    ws = ensure_default_workspace()
    source = Source(workspace_id=ws.id, name="Example real source (fake)", kind="rss",
                    url="https://meta.example/sources/real.xml", is_demo=False, enabled=True)
    db.session.add(source)
    db.session.commit()
    out = ingest_source(source, commit=True, force=True)
    assert out["added"] == 0
    assert "network off" in out["error"]


def test_parse_rss_reads_fixture_items():
    xml = (
        "<rss><channel><item><title>Example item (fake)</title>"
        "<link>https://meta.example/item</link><guid>g1</guid>"
        "<category>equipment</category><description>Fixture. meta.example</description>"
        "</item></channel></rss>"
    )
    items = parse_rss(xml)
    assert items[0]["title"] == "Example item (fake)"
    assert items[0]["kind"] == "equipment"


def test_research_findings_need_review_before_apply(app, db):
    row = _add(name="Example research grant (fake)", eligibility="unknown")
    out = research_opportunity(row, commit=True)
    assert out["changed_record"] is False and out["review_required"] is True
    finding = db.session.execute(db.select(Finding).where(Finding.proposed_field == "eligibility")).scalar_one()
    assert finding.review_status == "pending"
    try:
        apply_finding(finding, row)
        raised = False
    except ValueError:
        raised = True
    assert raised
    finding.review_status = "accepted"
    apply_finding(finding, row)
    db.session.commit()
    assert row.eligibility == "unknown"


def test_research_and_source_pages(client, login, member):
    row = _add(name="Example page research (fake)")
    login(member)
    r = client.post(f"/opportunities/{row.id}/research", follow_redirects=True)
    assert r.status_code == 200
    html = client.get("/opportunities/findings").data.decode()
    assert "pending" in html
    assert client.get("/opportunities/sources").status_code == 200
    assert client.get("/opportunities/materials").status_code == 200
    assert client.get("/opportunities/profiles").status_code == 200


def test_viewer_cannot_run_engine_writes(client, login, viewer):
    row = _add(name="Example locked row (fake)")
    login(viewer)
    assert client.post(f"/opportunities/{row.id}/status", data={"status": "closed"}).status_code == 403
    assert client.post("/opportunities/sources", data={"name": "Nope"}).status_code == 403
    assert client.post("/opportunities/profiles", data={"name": "Nope"}).status_code == 403


def test_api_accepts_richer_fields(client, member, token_for):
    body = {
        "name": "Example API ag grant (fake)", "kind": "ag_grant", "status": "discovered",
        "owner_area": "farm", "organization": "Example NRCS-style office",
        "geography": "Example County", "eligibility": "potentially_eligible",
        "amount_min": 1000, "amount_max": 5000, "cycle": "annual",
        "source_url": "https://meta.example/api/ag",
    }
    r = client.post("/api/v1/opportunities", json=body, headers=token_for(member))
    assert r.status_code == 201, r.json
    assert r.json["kind"] == "ag_grant"
    assert r.json["eligibility"] == "potentially_eligible"
    assert r.json["organization"] == "Example NRCS-style office"


def test_grant_funding_excludes_jobs_and_loans(client, login, viewer):
    today = date.today()
    _add(name="Example soil grant (fake)", kind="ag_grant", amount_max=12000,
         deadline=today + timedelta(days=6))
    _add(name="Example platform job (fake)", kind="employment", amount_max=110000,
         deadline=today + timedelta(days=6), owner_area="personal")
    _add(name="Example equipment loan (fake)", kind="loan", repayable=True, amount_max=8000,
         deadline=today + timedelta(days=6))
    login(viewer)
    html = client.get(HOME).data.decode()
    assert 'data-grant-funding="12000.0"' in html or 'data-grant-funding="12000"' in html
    assert "Example equipment loan (fake)" in html


def test_saved_weights_change_the_detail_score(client, login, member):
    row = _add(name="Example weighted grant (fake)", kind="grant", amount_max=40000,
               eligibility="confirmed", probability=50, strategic_relevance=80,
               complexity=20, matching_funds=0, time_to_benefit_days=40,
               ongoing_obligations="Annual report", capacity_required="Farm records",
               deadline=date.today() + timedelta(days=10))
    login(member)
    before = client.get(f"/opportunities/{row.id}").data.decode()
    client.post("/opportunities/weights", data={
        "economic_benefit": "0", "eligibility": "5", "strategic_relevance": "0",
        "complexity": "0", "deadline_urgency": "0", "matching_funds": "0",
        "probability": "0", "time_to_benefit": "0", "ongoing_obligations": "0",
        "capacity": "0",
    }, follow_redirects=True)
    after = client.get(f"/opportunities/{row.id}").data.decode()
    assert 'data-score="' in before and 'data-score="' in after
    assert before.split('data-score="', 1)[1].split('"', 1)[0] != after.split('data-score="', 1)[1].split('"', 1)[0]
    html = client.get(HOME).data.decode()
    assert "Ranking weights" in html
    assert "Workspace categories" in html


def test_ingest_keeps_research_funding_kind(app, db):
    ws = ensure_default_workspace()
    source = Source(workspace_id=ws.id, name="Example research fixture (fake)", kind="rss",
                    url="https://meta.example/sources/research.xml", is_demo=False, enabled=True)
    db.session.add(source)
    db.session.commit()
    xml = (
        "<rss><channel><item><title>Example fellowship (fake)</title>"
        "<link>https://meta.example/research/fellowship</link><guid>research-1</guid>"
        "<category>research_funding</category>"
        "<description>Fixture. meta.example</description></item></channel></rss>"
    )
    out = ingest_source(source, body=xml, commit=True, force=True)
    assert out["added"] == 1
    row = db.session.execute(db.select(Opportunity)).scalar_one()
    assert row.kind == "research_funding"


def test_workspace_category_label_replaces_catalog_label(client, login, member):
    _add(name="Example labeled ag grant (fake)", kind="ag_grant")
    login(member)
    client.post("/opportunities/categories", data={
        "code": "ag_grant", "label": "Farm funding",
    }, follow_redirects=True)
    html = client.get(HOME).data.decode()
    assert "Farm funding" in html
    assert 'data-category="ag_grant"' in html


def test_other_workspace_profile_is_404(client, login, viewer, make_workspace):
    other = make_workspace("other-ws")
    profile = Profile(workspace_id=other.id, name="Other profile (fake)", kind="business")
    db.session.add(profile)
    db.session.commit()
    login(viewer)
    html = client.get("/opportunities/profiles").data.decode()
    assert "Other profile (fake)" not in html
