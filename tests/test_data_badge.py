"""data_badge: recorded, example data, or none for live rows. Jinja global."""
from types import SimpleNamespace

from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.core.badges import data_badge
from platform_app.core.models import Series
from platform_app.core.testing import make_row
from platform_app.core.workspaces import ensure_default_workspace


def test_data_badge_three_states():
    assert data_badge(None) is None
    assert data_badge(SimpleNamespace(meta=None)) is None
    assert data_badge({"meta": {"source_url": "https://fred.stlouisfed.org/series/DGS10"}}) is None
    assert data_badge({"meta": {"source": "fred", "recorded_at": ""}}) is None
    assert data_badge({"meta": {"example": False}}) is None
    assert data_badge({"meta": {"example": "false"}}) is None

    example = data_badge({"meta": {"example": True, "source": "fixture", "recorded_at": "2026-01-02"}})
    assert example is not None and example.state == "example data"
    assert 'data-data-badge="example data"' in example.__html__()
    assert "example data" in str(example.__html__())

    recorded = data_badge(SimpleNamespace(meta={"source": "fred-fixture", "recorded_at": "2026-01-02T00:00:00Z"}))
    assert recorded.state == "recorded"
    html = str(recorded.__html__())
    assert 'data-data-badge="recorded"' in html
    assert 'data-badge-source' in html and "fred-fixture" in html
    assert 'data-badge-recorded-at' in html and "2026-01-02T00:00:00Z" in html

    hostile = data_badge({"metadata": {"source": "<img src=x>", "recorded_at": "2020-01-01"}})
    hostile_html = str(hostile.__html__())
    assert "<img" not in hostile_html
    assert "&lt;img src=x&gt;" in hostile_html


def test_data_badge_is_a_jinja_global(app):
    assert app.jinja_env.globals["data_badge"].__name__ == "data_badge_markup"
    tpl = app.jinja_env.from_string("{{ data_badge(row) }}")
    assert tpl.render(row={"meta": {"example": True}}).strip().startswith("<span")
    assert tpl.render(row={"meta": {"source_url": "https://example.invalid"}}) == ""
    recorded = tpl.render(row={"meta": {"source": "bls", "recorded_at": "2024-05-01"}})
    assert "recorded" in recorded and "bls" in recorded and "2024-05-01" in recorded


def _commodity(db, meta, ext):
    ws = ensure_default_workspace()
    series = Series(source="fake", external_id=ext, title=f"Badge {ext}", units="USD", meta=meta)
    db.session.add(series)
    db.session.commit()
    return make_row(Commodity, name=f"Badge {ext}", category="grains", unit="bushel",
                    series_id=series.id, workspace_id=ws.id)


def test_commodity_detail_shows_example_and_recorded_badges(client, login, viewer, db):
    example = _commodity(db, {"example": True}, "BADGE-EX")
    recorded = _commodity(db, {"source": "pinksheet-fixture", "recorded_at": "2026-03-01"}, "BADGE-REC")
    live = _commodity(db, {"source_url": "https://example.invalid/live"}, "BADGE-LIVE")
    login(viewer)
    example_html = client.get(f"/commodities/{example.id}").data.decode()
    recorded_html = client.get(f"/commodities/{recorded.id}").data.decode()
    live_html = client.get(f"/commodities/{live.id}").data.decode()
    assert 'data-data-badge="example data"' in example_html
    assert "example data" in example_html
    assert 'data-data-badge="recorded"' in recorded_html
    assert "pinksheet-fixture" in recorded_html and "2026-03-01" in recorded_html
    assert "data-data-badge" not in live_html
