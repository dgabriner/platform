"""Commodities price summary and alert thresholds (fake series, no network)."""

from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.apps.commodities.pricing import commodity_row_summary, watched_summaries
from platform_app.core.data.fake_seed import ensure_fake_series
from platform_app.core.data.observations import latest_date, upsert_observations
from platform_app.core.testing import make_row


def test_alert_above_and_below_flags(app, db):
    ensure_fake_series(commit=True)
    from platform_app.core.data.fake_seed import fake_series_by_key
    wheat = fake_series_by_key()["FAKE-WHEAT-DEMO"]
    today = latest_date(wheat.id)          # the seed's last day: date.today() can pass midnight after the seed
    upsert_observations(wheat.id, [(today, 9.5)], commit=True)

    above = make_row(Commodity, name="Alert above (fake)", watching=True, series_id=wheat.id,
                     alert_above=8.0, category="grains", unit="bushel")
    row = commodity_row_summary(above)
    assert row["alert"] == "above" and row["summary"]["latest"] == 9.5

    upsert_observations(wheat.id, [(today, 4.0)], commit=True)
    below = make_row(Commodity, name="Alert below (fake)", watching=True, series_id=wheat.id,
                     alert_below=5.0, category="grains", unit="bushel")
    assert commodity_row_summary(below)["alert"] == "below"


def test_home_shows_price_summary_section(client, login, viewer, app, db):
    ensure_fake_series(commit=True)
    from platform_app.apps.commodities import seed
    seed()
    db.session.commit()
    login(viewer)
    html = client.get("/commodities/").data.decode()
    assert 'data-price-summary' in html and "Price changes" in html
    assert 'data-row="commodity-summary"' in html


def test_watched_summaries_skips_unwatched(app, db):
    rows = [
        make_row(Commodity, name="Watched (fake)", watching=True, category="x", unit="u"),
        make_row(Commodity, name="Idle (fake)", watching=False, category="x", unit="u"),
    ]
    out = watched_summaries(rows)
    assert len(out) == 1 and out[0]["commodity"].name == "Watched (fake)"
