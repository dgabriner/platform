"""World Data search sources: oil seed hits, token scope, workspace isolation."""
from platform_app.apps.worlddata.models.claim import Claim
from platform_app.apps.worlddata.models.evidence import Evidence
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.apps.worlddata.seed_data import OIL_THESIS
from platform_app.core.testing import make_row


def _api(client, q, headers=None):
    return client.get("/api/v1/search", query_string={"q": q}, headers=headers or {})


def _group(resp, label):
    return next((g for g in resp.json["results"] if g["app"] == "worlddata" and g["label"] == label), None)


def test_token_with_worlddata_read_finds_seeded_oil_thesis(client, db, scoped_token):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    thesis = db.session.execute(
        db.select(Thesis).where(Thesis.title == OIL_THESIS["title"])).scalar_one()
    hr = scoped_token(["search:read", "worlddata:read"], ceiling="viewer")
    r = _api(client, "scarce", hr)
    assert r.status_code == 200
    theses = _group(r, "Theses")
    assert theses is not None
    hit = next(it for it in theses["items"] if it["title"] == OIL_THESIS["title"])
    assert hit["url"] == f"/worlddata/theses/{thesis.id}"
    # Seeded claims and evidence are searchable under the same scope.
    # Oil-specific phrase (multi-macro seeds also use "volatility" on shipping).
    r = _api(client, "middle distillates", hr)
    claims = _group(r, "Claims")
    assert claims is not None and any("Diesel and refining" in it["title"] for it in claims["items"])
    assert all(it["url"] == f"/worlddata/theses/{thesis.id}" for it in claims["items"])
    r = _api(client, "curve still tight", hr)
    evidence = _group(r, "Evidence")
    assert evidence is not None and any("curve" in it["title"].lower() for it in evidence["items"])
    assert all(it["url"] == f"/worlddata/theses/{thesis.id}" for it in evidence["items"])


def test_token_without_worlddata_read_skips_worlddata_sources(client, db, scoped_token):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()
    r = _api(client, "scarce", scoped_token(["search:read"], ceiling="viewer"))
    assert r.status_code == 200 and r.json["results"] == []
    r = _api(client, "scarce", scoped_token(["search:read", "commodities:read"], ceiling="viewer"))
    assert r.status_code == 200
    assert all(g["app"] != "worlddata" for g in r.json["results"])
    assert OIL_THESIS["title"] not in r.get_data(as_text=True)


def test_worlddata_search_workspace_isolation(client, make_workspace, scoped_token):
    other = make_workspace("wd-other-ws")
    make_row(Thesis, title="Oil default only", domain="oil_energy")
    make_row(Thesis, title="Oil other only", domain="oil_energy", workspace_id=other.id)
    r = _api(client, "oil", scoped_token(["search:read", "worlddata:read"], ceiling="viewer"))
    theses = _group(r, "Theses")
    assert theses is not None and [it["title"] for it in theses["items"]] == ["Oil default only"]
    r = _api(client, "oil", scoped_token(
        ["search:read", "worlddata:read"], ceiling="viewer", workspace=other))
    theses = _group(r, "Theses")
    assert theses is not None and [it["title"] for it in theses["items"]] == ["Oil other only"]


def test_claim_and_evidence_deep_link_to_thesis(client, scoped_token):
    thesis = make_row(Thesis, title="Parent thesis", domain="oil_energy")
    claim = make_row(Claim, thesis_id=thesis.id, text="Zephyr claim text about oil", kind="claim")
    evidence = make_row(Evidence, thesis_id=thesis.id, title="Zephyr evidence note", stance="support")
    r = _api(client, "zephyr", scoped_token(["search:read", "worlddata:read"], ceiling="viewer"))
    assert r.status_code == 200
    claims = _group(r, "Claims")
    evidence_g = _group(r, "Evidence")
    assert claims is not None and claims["items"][0]["id"] == claim.id
    assert claims["items"][0]["url"] == f"/worlddata/theses/{thesis.id}"
    assert evidence_g is not None and evidence_g["items"][0]["id"] == evidence.id
    assert evidence_g["items"][0]["url"] == f"/worlddata/theses/{thesis.id}"
