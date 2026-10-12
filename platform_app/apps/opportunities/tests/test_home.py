"""Home page, CSV import, home_summary card, and workspace isolation. No network."""
import re
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path

import pytest

from platform_app.apps.opportunities.import_csv import (
    MAX_IMPORT_ROWS,
    MAX_UPLOAD_BYTES,
    ImportLimitError,
    decode_upload,
    import_opportunities_csv,
    parse_opportunities_csv,
)
from platform_app.apps.opportunities.models.opportunity import Opportunity
from platform_app.apps.opportunities.numbers import parse_amount
from platform_app.apps.opportunities.summary import home_summary
from platform_app.core.extensions import db
from platform_app.core.workspaces import ensure_default_workspace

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "opportunities.csv"
HOME = "/opportunities/"


def _run_import(app, text):
    """Import outside a browser request, still inside a request so the workspace resolves."""
    ensure_default_workspace()
    with app.test_request_context(HOME):
        return import_opportunities_csv(text)


def _add(**kwargs):
    ws = kwargs.pop("workspace_id", None) or ensure_default_workspace().id
    data = dict(name="Example lead (fake)", kind="grant", status="new", owner_area="sf_lv",
                source_url="https://meta.example/lead", notes="Fixture row. meta.example")
    data.update(kwargs)
    obj = Opportunity(workspace_id=ws, **data)
    db.session.add(obj)
    db.session.commit()
    return obj


def test_parse_amount_rejects_non_finite_and_reads_money():
    assert parse_amount("$1,250.50") == 1250.50
    assert parse_amount(3) == 3.0
    with pytest.raises(ValueError):
        parse_amount("inf")
    with pytest.raises(ValueError):
        parse_amount(float("nan"))
    with pytest.raises(ValueError):
        parse_amount("1e309")


def test_parse_amount_refuses_negative_and_text():
    with pytest.raises(ValueError):
        parse_amount("-5")
    with pytest.raises(ValueError):
        parse_amount("not-a-number")
    with pytest.raises(ValueError):
        parse_amount("")


def test_home_groups_by_type_and_shows_30_day_deadlines(client, login, viewer):
    today = date.today()
    inside = _add(name="Example grant due soon (fake)", kind="grant", deadline=today + timedelta(days=30),
                  owner_area="farm")
    _add(name="Example loan later (fake)", kind="loan", deadline=today + timedelta(days=31),
         owner_area="sf_lv")
    _add(name="Example land yesterday (fake)", kind="land", deadline=today - timedelta(days=1),
         owner_area="sf_state")
    login(viewer)
    html = client.get(HOME).data.decode()
    assert 'data-app-home="opportunities"' in html
    assert 'data-upcoming-count="1"' in html
    assert f'data-upcoming="{inside.id}"' in html
    assert f'data-deadline="{inside.deadline.isoformat()}"' in html
    assert "Example loan later (fake)" in html
    assert 'data-type-group="grant"' in html and 'data-type-group="loan"' in html
    assert 'data-type-group="business"' in html and 'data-type-group="land"' in html
    assert "SF/LV" in html and "SF State" in html and "Farm" in html
    assert "256 KiB" in html and "500 rows" in html
    assert "meta.example" in html
    assert 'name="csrf-token"' in html


def test_home_summary_window_is_inclusive(db):
    today = date(2026, 10, 9)
    ws = ensure_default_workspace().id
    _add(name="On the last day (fake)", deadline=today + timedelta(days=30))
    _add(name="One day past (fake)", deadline=today + timedelta(days=31))
    _add(name="Today (fake)", deadline=today)
    summary = home_summary(ws, today=today)
    names = {row.name for row in summary["upcoming"]}
    assert names == {"On the last day (fake)", "Today (fake)"}
    assert summary["by_type"]["grant"] == 3
    assert summary["window_days"] == 30


def test_dashboard_home_summary_card(client, login, viewer):
    today = date.today()
    _add(name="Example card grant (fake)", deadline=today + timedelta(days=2), kind="business",
         owner_area="personal")
    login(viewer)
    html = client.get("/dashboard").data.decode()
    assert 'data-home-summary="opportunities"' in html
    assert 'data-summary-type="business"' in html
    assert 'data-upcoming-count="1"' in html
    assert "Example card grant (fake)" in html


def test_other_workspace_row_is_404(client, login, viewer, make_workspace, token_for, member):
    other = make_workspace("other-ws")
    theirs = _add(name="Other workspace lead (fake)", workspace_id=other.id)
    login(viewer)
    assert client.get(f"/opportunities/{theirs.id}").status_code == 404
    assert "Other workspace lead (fake)" not in client.get(HOME).data.decode()
    assert client.get(f"/api/v1/opportunities/{theirs.id}",
                      headers=token_for(member)).status_code == 404


def test_detail_hides_non_http_source(client, login, viewer):
    row = _add(name="Safe source (fake)", source_url="https://meta.example/safe")
    db.session.execute(db.text("UPDATE opp_opportunities SET source_url = :url WHERE id = :id"),
                       {"url": "javascript:alert(1)", "id": row.id})
    db.session.commit()
    db.session.expire_all()
    login(viewer)
    html = client.get(f"/opportunities/{row.id}").data.decode()
    assert "javascript:alert(1)" in html
    assert 'href="javascript:alert(1)"' not in html
    assert "noopener noreferrer" not in html


def test_detail_links_http_source(client, login, viewer):
    row = _add(name="Linked source (fake)")
    login(viewer)
    html = client.get(f"/opportunities/{row.id}").data.decode()
    assert 'href="https://meta.example/lead"' in html
    assert 'rel="noopener noreferrer"' in html


def test_viewer_cannot_write_member_can(client, login, viewer, member):
    login(viewer)
    assert client.post(HOME, data={"name": "Nope"}).status_code == 403
    assert client.post("/opportunities/import", data={}).status_code == 403
    client.post("/logout")
    login(member)
    r = client.post(HOME, data={
        "name": "Example member grant (fake)", "kind": "grant",
        "source_url": "https://meta.example/member", "amount_min": "1000", "amount_max": "2000",
        "deadline": "2026-10-20", "status": "new", "owner_area": "sf_state",
        "notes": "Fixture row. meta.example",
    }, follow_redirects=True)
    assert r.status_code == 200
    assert "Example member grant (fake)" in r.data.decode()
    assert "SF State" in r.data.decode()


def test_csrf_on_every_post(app, client, login, member):
    login(member)
    app.config["CSRF_ENABLED"] = True
    assert client.post(HOME, data={"name": "No token"}).status_code == 400
    assert client.post("/opportunities/import", data={"file": "x"}).status_code == 400
    assert client.post("/opportunities/opportunities/", data={"name": "No token"}).status_code == 400
    page = client.get(HOME).data.decode()
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    r = client.post(HOME, data={
        "name": "Example csrf grant (fake)", "kind": "land", "owner_area": "personal",
        "status": "new", "source_url": "https://meta.example/csrf",
        "notes": "Fixture row. meta.example", "csrf_token": token,
    }, follow_redirects=True)
    assert r.status_code == 200 and "Example csrf grant (fake)" in r.data.decode()


def test_fixture_csv_imports_without_network(client, login, member, monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("source URL was fetched")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    text = FIXTURE.read_text(encoding="utf-8")
    assert "meta.example" in text
    rows, errors = parse_opportunities_csv(text)
    assert errors == [] and len(rows) == 3
    login(member)
    uploaded = client.post(
        "/opportunities/import",
        data={"file": (BytesIO(FIXTURE.read_bytes()), "opportunities.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert uploaded.status_code == 200
    html = uploaded.get_data(as_text=True)
    assert "Import complete" in html and "3 added" in html
    saved = db.session.execute(db.select(Opportunity).order_by(Opportunity.id)).scalars().all()
    assert saved[0].amount_min == 5000 and saved[0].owner_area == "farm"
    assert saved[1].amount_min == 10000 and saved[1].owner_area == "sf_lv"
    assert all(row.source_url.startswith("https://meta.example/") for row in saved)
    assert all("meta.example" in (row.notes or "") for row in saved)
    assert "Example bakery grant (fake)" in html
    assert 'data-type-group="grant"' in html


def test_import_reports_per_line_errors_and_keeps_good_rows(app, db):
    text = (
        "name,type,amount_min,amount_max,source_url,owner_area,notes\n"
        "Example good grant (fake),grant,100,200,https://meta.example/good,Farm,Fixture row. meta.example\n"
        "Example bad amount (fake),loan,inf,10,https://meta.example/bad,SF State,Fixture row. meta.example\n"
        "Example bad url (fake),land,1,2,javascript:alert(1),Personal,Fixture row. meta.example\n"
    )
    result = _run_import(app, text)
    assert result["added"] == 1
    assert any(err.startswith("line 3:") for err in result["errors"])
    assert any(err.startswith("line 4:") for err in result["errors"])
    names = {row.name for row in db.session.execute(db.select(Opportunity)).scalars()}
    assert names == {"Example good grant (fake)"}


def test_import_caps():
    with pytest.raises(ImportLimitError):
        decode_upload(b"x" * (MAX_UPLOAD_BYTES + 1))
    header = "name,notes\n"
    body = "".join(f"Example row {i} (fake),Fixture row. meta.example\n" for i in range(MAX_IMPORT_ROWS + 1))
    with pytest.raises(ImportLimitError):
        parse_opportunities_csv(header + body)
    wide = header + "".join(
        f"Example row {i} (fake),Fixture row. meta.example\n" for i in range(MAX_IMPORT_ROWS)
    )
    rows, errors = parse_opportunities_csv(wide)
    assert errors == [] and len(rows) == MAX_IMPORT_ROWS


def test_import_quotes_formula_notes(app, db):
    text = "name,notes,source_url\nExample formula (fake),=CMD(),https://meta.example/formula\n"
    result = _run_import(app, text)
    assert result["added"] == 1 and result["errors"] == []
    row = db.session.execute(db.select(Opportunity)).scalar_one()
    assert row.notes.startswith("'=")
    assert row.source_url == "https://meta.example/formula"


def test_reimport_updates_by_name(app, db):
    text = "name,status,notes\nExample same (fake),new,Fixture row. meta.example\n"
    assert _run_import(app, text)["added"] == 1
    again = "name,status,amount_min,notes\nExample same (fake),won,50,Fixture row. meta.example\n"
    result = _run_import(app, again)
    assert result == {"added": 0, "updated": 1, "errors": []}
    row = db.session.execute(db.select(Opportunity)).scalar_one()
    assert row.status == "won" and row.amount_min == 50


def test_import_over_cap_is_400(client, login, member):
    login(member)
    raw = b"name\n" + b"x" * (MAX_UPLOAD_BYTES + 1)
    uploaded = client.post(
        "/opportunities/import",
        data={"file": (BytesIO(raw), "big.csv")},
        content_type="multipart/form-data",
    )
    assert uploaded.status_code == 400


def test_amount_range_rejected_on_api(client, member, token_for):
    from platform_app.apps.opportunities.tests.test_opportunities import _sample
    body = {**_sample(), "amount_min": 20, "amount_max": 5}
    r = client.post("/api/v1/opportunities", json=body, headers=token_for(member))
    assert r.status_code == 422
    bad_url = {**_sample(), "source_url": "javascript:alert(1)"}
    assert client.post("/api/v1/opportunities", json=bad_url, headers=token_for(member)).status_code == 422


def test_seed_rows_show_example_badge_and_typed_notes_do_not(client, login, viewer):
    from platform_app.apps.opportunities import SEED_NOTE
    _add(name="Seeded row", notes=SEED_NOTE, deadline=date.today() + timedelta(days=3))
    _add(name="Real row", notes="Fake example opportunity (typed by hand)", deadline=date.today() + timedelta(days=3))
    login(viewer)
    html = client.get(HOME).data.decode()
    assert html.count('data-data-badge="example data"') >= 1
    seeded = re.search(r'<tr data-row="opportunity"[^>]*data-meta="example"[^>]*>.*?</tr>', html, re.S)
    assert seeded and "Seeded row" in seeded.group(0)
    assert not re.search(r'<tr data-row="opportunity"[^>]*data-meta="example"[^>]*>(?:(?!</tr>).)*Real row', html, re.S)
