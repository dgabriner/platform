"""Deterministic weekly movers summary (C4); AI client seam stays unused."""
from datetime import date, timedelta

from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.apps.commodities.weekly import render_weekly_summary_text, summarize_weekly
from platform_app.core.data.fake_seed import ensure_fake_series, fake_series_by_key
from platform_app.core.data.observations import upsert_observations
from platform_app.core.testing import make_row
from platform_app.core.workspaces import ensure_default_workspace


def test_summarize_weekly_deterministic_and_ai_seam(app, db):
    ws = ensure_default_workspace()
    ensure_fake_series(commit=True)
    wheat = fake_series_by_key()["FAKE-WHEAT-DEMO"]
    today = date(2026, 3, 10)                      # fixed: never depends on the run date
    upsert_observations(wheat.id, [
        (today - timedelta(days=10), 10.0),
        (today - timedelta(days=3), 11.0),
        (today, 12.0),
    ], commit=True)
    make_row(Commodity, workspace_id=ws.id, name="Weekly Wheat", category="grains", unit="bu",
             series_id=wheat.id, watching=True)

    out = summarize_weekly(ws.id, as_of=today, window_days=7)
    assert out["summary_source"] == "deterministic"
    assert out["ai_deferred"] is True
    assert out["movers"] and out["movers"][0]["name"] == "Weekly Wheat"
    assert out["movers"][0]["change_pct"] is not None
    assert "Top movers" in out["summary_text"]
    assert "AI narrative deferred" in out["summary_text"]

    # Future AI seam: injectable client replaces the text
    def fake_ai(payload):
        return f"AI saw {len(payload['movers'])} movers"

    out2 = summarize_weekly(ws.id, as_of=today, ai_client=fake_ai)
    assert out2["summary_source"] == "ai_client" and out2["ai_deferred"] is False
    assert out2["summary_text"] == "AI saw 1 movers"


def test_weekly_page_and_api(client, login, viewer, admin_user, token_for, app, db):
    from platform_app.apps.commodities import seed
    ensure_fake_series(commit=True)
    seed()
    db.session.commit()
    login(viewer)
    r = client.get("/commodities/weekly")
    assert r.status_code == 200
    html = r.data.decode()
    assert 'data-commodities-weekly' in html and "Weekly movers" in html
    assert "deterministic" in html or "deferred" in html.lower()

    h = token_for(admin_user)
    r = client.get("/api/v1/commodities/weekly-summary", headers=h)
    assert r.status_code == 200
    j = r.get_json()
    assert j["summary_source"] == "deterministic" and j["ai_deferred"] is True
    assert "summary_text" in j


def test_render_text_handles_empty_payload():
    text = render_weekly_summary_text({
        "as_of": "2026-10-07", "window_days": 7, "movers": [],
        "basket": {"count": 0, "avg_change_pct": None}, "alerts_fired": [],
    })
    assert "No watched commodities" in text


def test_alerts_window_is_bounded_by_as_of(app, db):
    """Events after as_of (and before the window) are not counted; fixed dates only."""
    from datetime import datetime

    from platform_app.core.models import AlertEvent, AlertRule, Series
    ws = ensure_default_workspace()
    s = make_row(Series, source="fake", external_id="WINDOW-TEST", title="Window test")
    rule = make_row(AlertRule, workspace_id=ws.id, series_id=s.id, kind="above", threshold=0.5,
                    name="Window rule")
    as_of = date(2026, 3, 10)
    for i, (created, obs) in enumerate([
        (datetime(2026, 3, 2, 12, 0), date(2026, 3, 2)),    # before the 7 day window
        (datetime(2026, 3, 5, 12, 0), date(2026, 3, 5)),    # inside
        (datetime(2026, 3, 10, 23, 59), date(2026, 3, 10)),  # inside, last minute of as_of
        (datetime(2026, 3, 11, 0, 1), date(2026, 3, 11)),   # after as_of: excluded
    ]):
        db.session.add(AlertEvent(workspace_id=ws.id, rule_id=rule.id, series_id=s.id,
                                  observation_date=obs, value=1.0 + i, message=f"ev{i}", created_at=created))
    db.session.commit()
    out = summarize_weekly(ws.id, as_of=as_of, window_days=7)
    assert sorted(a["message"] for a in out["alerts_fired"]) == ["ev1", "ev2"]
