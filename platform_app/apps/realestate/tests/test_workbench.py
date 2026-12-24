"""Acquisition workbench: pipeline, fast add, dossier questions, compare, underwriting.

Synthetic examples only. Listing URLs are stored and never fetched. No network.
"""
from platform_app.apps.realestate.compare import comparison_table, parse_ids
from platform_app.apps.realestate.dossier import dossier_for
from platform_app.apps.realestate.examples import WORKBENCH_EXAMPLES, load_workbench_examples
from platform_app.apps.realestate.models.property import Property
from platform_app.apps.realestate.pipeline import STATUSES, on_shortlist
from platform_app.apps.realestate.underwrite import remaining_balance, run_scenario
from platform_app.core.testing import make_row


def test_legacy_statuses_still_on_pipeline():
    for s in ("new", "watching", "visited", "passed"):
        assert s in STATUSES
    assert on_shortlist("watching") is True
    assert on_shortlist("passed") is False
    assert on_shortlist("closed") is False
    assert on_shortlist("due_diligence") is True


def test_fast_add_from_listing_url_does_not_fetch(client, login, member, db):
    login(member)
    r = client.post("/realestate/fast", data={
        "listing_url": "https://example.com/fake-lot",
        "county": "Lake",
        "price": "189000",
        "acreage": "1.2",
    }, follow_redirects=True)
    assert r.status_code == 200
    prop = db.session.execute(db.select(Property).filter_by(listing_url="https://example.com/fake-lot")).scalar_one()
    assert prop.status == "discovered"
    assert prop.listing_url == "https://example.com/fake-lot"
    html = client.get(f"/realestate/{prop.id}").data.decode()
    assert "https://example.com/fake-lot" in html
    assert "data-dossier-intel" in html


def test_fast_add_rejects_javascript_url(client, login, member, db):
    login(member)
    r = client.post("/realestate/fast", data={"listing_url": "javascript:alert(1)", "name": "Bad"},
                    follow_redirects=True)
    assert r.status_code == 200
    assert db.session.execute(db.select(Property).filter_by(name="Bad")).first() is None


def test_stage_and_listing_status_stay_separate(client, login, member, db):
    p = make_row(Property, name="Stage split (fake)", status="researching", listing_status="active")
    login(member)
    r = client.post(f"/realestate/{p.id}/edit", data={
        "name": p.name, "status": "due_diligence", "listing_status": "pending",
        "kind": "listing",
    }, follow_redirects=True)
    assert r.status_code == 200
    db.session.refresh(p)
    assert p.status == "due_diligence"
    assert p.listing_status == "pending"


def test_missing_zoning_asks_a_question_and_does_not_invent(app):
    p = make_row(Property, name="No zoning (fake)", status="researching")
    d = dossier_for(p, [])
    zoning = next(i for i in d["fields"] if i["field"] == "zoning")
    assert zoning["value"] is None and zoning["fact_kind"] == "unknown"
    assert any(q["field"] == "zoning" for q in d["questions"])
    assert d["completeness_pct"] < 100


def test_dossier_fact_kind_roundtrip(client, login, member, db):
    p = make_row(Property, name="Fact parcel (fake)", apn="EX-1", acreage=10)
    login(member)
    r = client.post(f"/realestate/{p.id}/facts", data={
        "field_key": "zoning", "value_text": "AE", "fact_kind": "verified",
        "source": "county GIS printout (fake)",
    }, follow_redirects=True)
    assert r.status_code == 200
    html = r.data.decode()
    assert "AE" in html and "verified" in html
    assert 'data-dd="zoning"' not in html


def test_compare_table_and_page(client, login, viewer, db):
    a = make_row(Property, name="Compare A (fake)", price=200000, acreage=10, latitude=38.5, longitude=-122.2,
                 status="shortlisted")
    b = make_row(Property, name="Compare B (fake)", price=300000, acreage=20, latitude=39.1, longitude=-123.0,
                 status="researching")
    table = comparison_table([a, b])
    assert table["count"] == 2
    assert table["columns"][0]["price"] == 200000
    assert table["columns"][0]["straight_line_miles"] is not None
    login(viewer)
    html = client.get(f"/realestate/compare?ids={a.id}&ids={b.id}").data.decode()
    assert "data-compare-table" in html
    assert "Compare A (fake)" in html and "Compare B (fake)" in html
    assert "Straight-line miles from SF" in html


def test_parse_ids_caps_at_six():
    assert parse_ids(["1,2,3,4,5,6,7"]) == [1, 2, 3, 4, 5, 6]


def test_underwrite_conventional_sample():
    result = run_scenario({
        "name": "Base",
        "financing_kind": "conventional",
        "purchase_price": 200000,
        "down_payment_pct": 20,
        "loan_rate_pct": 6.5,
        "loan_term_years": 30,
        "closing_cost": 4000,
        "rehab_cost": 0,
        "rent_monthly": 1500,
        "vacancy_pct": 5,
        "tax_annual": 2400,
        "insurance_annual": 1800,
        "utilities_monthly": 0,
        "opex_monthly": 0,
        "capex_annual": 0,
        "target_coc_pct": 8,
        "target_dscr": 1.25,
    })
    assert result["loan_amount"] == 160000
    assert result["monthly_payment"] == 1011.31
    assert result["cash_invested"] == 44000
    assert result["effective_gross_income"] == 17100
    assert result["noi"] == 12900
    assert result["dscr"] is not None and result["dscr"] > 1
    assert result["max_offer"]["suggested_max_offer"] is not None
    assert len(result["sensitivity"]) == 5


def test_cash_purchase_has_no_debt_service():
    result = run_scenario({
        "financing_kind": "cash",
        "purchase_price": 189000,
        "closing_cost": 3000,
        "rehab_cost": 10000,
        "rent_monthly": 1200,
        "vacancy_pct": 5,
        "tax_annual": 2000,
        "insurance_annual": 1500,
    })
    assert result["loan_amount"] == 0
    assert result["monthly_payment"] is None
    assert result["dscr"] is None
    assert result["cash_invested"] == 202000


def test_remaining_balance_zero_rate():
    assert remaining_balance(120000, 0, 10, 60) == 60000.0


def test_underwrite_page_saves_scenario(client, login, member, db):
    p = make_row(Property, name="UW parcel (fake)", price=200000, acreage=10)
    login(member)
    r = client.post(f"/realestate/{p.id}/scenarios", data={
        "name": "Conventional base",
        "financing_kind": "conventional",
        "purchase_price": "200000",
        "down_payment_pct": "20",
        "loan_rate_pct": "6.5",
        "loan_term_years": "30",
        "rent_monthly": "1500",
        "tax_annual": "2400",
        "insurance_annual": "1800",
    }, follow_redirects=True)
    assert r.status_code == 200
    html = r.data.decode()
    assert "data-underwrite-page" in html
    assert "Conventional base" in html
    assert "data-max-offer" in html


def test_workbench_examples_are_fake_and_idempotent(app, db):
    from platform_app.core.workspaces import ensure_default_workspace
    ws = ensure_default_workspace().id
    first = load_workbench_examples(ws)
    second = load_workbench_examples(ws)
    assert first["added"] == 4 and second["added"] == 0
    names = {p.name for p in db.session.execute(db.select(Property)).scalars()}
    for row in WORKBENCH_EXAMPLES:
        assert row[0] in names
        assert row[0].endswith("(fake)")
    urls = {p.listing_url for p in db.session.execute(db.select(Property)).scalars()}
    assert urls <= {"https://example.com/fake-workbench", None} or all(
        (u or "").startswith("https://example.com/") for u in urls if u
    )


def test_home_shows_workbench(client, login, viewer):
    login(viewer)
    html = client.get("/realestate/").data.decode()
    assert "data-workbench" in html
    assert "Acquisition workbench" in html
    assert "Due diligence" in html or "due diligence" in html.lower() or "Discovered" in html


def test_home_counts_legacy_new_and_watching(client, login, viewer):
    make_row(Property, name="Legacy new (fake)", status="new")
    make_row(Property, name="Legacy watching (fake)", status="watching")
    login(viewer)
    html = client.get("/realestate/").data.decode()
    assert "New (legacy) 1" in html
    assert "Watching (legacy) 1" in html


def test_research_summary_lists_questions(client, login, viewer):
    p = make_row(Property, name="Summary parcel (fake)", status="researching")
    login(viewer)
    html = client.get(f"/realestate/{p.id}/summary").data.decode()
    assert "data-research-summary" in html
    assert "Due diligence questions" in html
    assert "zoning" in html.lower() or "Zoning" in html


def test_other_workspace_compare_is_404(client, login, viewer, make_workspace):
    other = make_workspace("other-ws")
    p = make_row(Property, workspace_id=other.id, name="Theirs compare (fake)")
    login(viewer)
    assert client.get(f"/realestate/compare?ids={p.id}").status_code == 404


def test_viewer_cannot_fast_add(client, login, viewer):
    login(viewer)
    assert client.post("/realestate/fast", data={"name": "Nope"}).status_code == 403
