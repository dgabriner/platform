"""Commodity detail page and API (P4.0 / P4.2): latest price, 5 year range, seasonality,
recent observations, alert rules and watchlists, all from stored observations (no network),
current workspace only."""
from datetime import date, timedelta

import pytest

from platform_app.apps.commodities.detail import five_year_range, recent_observations, seasonality
from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.core.data.observations import upsert_observations
from platform_app.core.extensions import db as _db
from platform_app.core.testing import make_row
from platform_app.core.workspaces import ensure_default_workspace


def _series(ext="TEST-DETAIL", points=()):
    from platform_app.core.models import Series
    s = Series(source="fake", external_id=ext, title=f"Test {ext} (fake)", units="USD per bushel")
    _db.session.add(s)
    _db.session.commit()
    if points:
        upsert_observations(s.id, list(points), commit=True)
    return s


def _daily(n, start_value=10.0, step=0.5, end=None):
    end = end or date.today()          # read per call, not at import (midnight flake)
    return [(end - timedelta(days=n - 1 - i), start_value + i * step) for i in range(n)]


def _commodity(series=None, workspace=None, **kw):
    kw.setdefault("name", "Detail Wheat (fake)")
    return make_row(Commodity, workspace_id=(workspace or ensure_default_workspace()).id,
                    category="grains", unit="bushel", series_id=series.id if series else None, **kw)


def _watchlist(series, workspace, name):
    from platform_app.core.models import Watchlist, WatchlistItem
    w = Watchlist(workspace_id=workspace.id, name=name)
    _db.session.add(w)
    _db.session.flush()
    _db.session.add(WatchlistItem(workspace_id=workspace.id, watchlist_id=w.id, series_id=series.id))
    _db.session.commit()
    return w


# --- builder ---------------------------------------------------------------------------
def test_five_year_range_uses_only_the_last_five_years(app, today):
    old = [(today - timedelta(days=365 * 6), 1000.0)]          # outside the window: ignored
    s = _series(points=old + [(today - timedelta(days=30), 4.0), (today - timedelta(days=10), 8.0),
                              (today, 7.0)])
    r = five_year_range(s.id, today=today)
    assert (r["low"], r["high"], r["points"]) == (4.0, 8.0, 3)
    assert r["average"] == pytest.approx(19 / 3, abs=1e-4)
    assert r["position_pct"] == 75.0                            # 7 is 3/4 of the way from 4 to 8
    assert r["since"] == (today - timedelta(days=30)).isoformat()


def test_five_year_range_flat_and_empty(app, today):
    flat = _series("FLAT", [(today - timedelta(days=1), 5.0), (today, 5.0)])
    assert five_year_range(flat.id, today=today)["position_pct"] is None
    assert five_year_range(_series("EMPTY").id, today=today) is None


def test_five_year_range_empty_window_ignores_old_points(app, today):
    """Points older than the 5 year window alone still yield None (no rows in the window)."""
    s = _series("OLD-ONLY", [(today - timedelta(days=365 * 6), 42.0)])
    assert five_year_range(s.id, today=today) is None


def test_five_year_range_known_min_max_avg_and_latest(app, today):
    """Known values: SQL aggregates and the single latest row must match hand-computed numbers."""
    points = [(today - timedelta(days=4), 10.0), (today - timedelta(days=3), 20.0),
              (today - timedelta(days=2), 30.0), (today - timedelta(days=1), 40.0),
              (today, 15.0)]
    s = _series("KNOWN-AGG", points)
    r = five_year_range(s.id, today=today)
    assert (r["low"], r["high"], r["points"]) == (10.0, 40.0, 5)
    assert r["average"] == pytest.approx(23.0, abs=1e-4)
    assert r["since"] == (today - timedelta(days=4)).isoformat()
    # latest is 15: (15-10)/(40-10)*100 = 16.7
    assert r["position_pct"] == 16.7


def test_seasonality_empty_and_known_months(app, today):
    assert seasonality(_series("NO-OBS").id, today=today) is None
    # Jan across two years averages to 15; current year March only
    points = [(date(today.year - 2, 1, 15), 10.0), (date(today.year - 1, 1, 10), 20.0),
              (date(today.year, 3, 5), 7.0), (date(today.year, 3, 20), 9.0)]
    s = _series("SEAS-KNOWN", points)
    # test-change: seasonality ignores dates after today, so March stays empty until 20 March.
    as_of = today if today >= date(today.year, 3, 20) else date(today.year, 3, 20)
    r = seasonality(s.id, today=as_of)
    assert r["year"] == as_of.year
    assert len(r["months"]) == 12
    jan = r["months"][0]
    assert jan["label"] == "Jan" and jan["avg"] == pytest.approx(15.0) and jan["current"] is None
    mar = r["months"][2]
    assert mar["label"] == "Mar" and mar["avg"] == pytest.approx(8.0) and mar["current"] == pytest.approx(8.0)
    assert r["months"][5]["avg"] is None and r["months"][5]["current"] is None


def test_detail_page_shows_seasonality(client, login, viewer, today):
    points = [(date(today.year - 1, 6, 1), 4.0), (date(today.year, 6, 15), 6.0)]
    c = _commodity(_series("SEAS-PAGE", points))
    login(viewer)
    html = client.get(f"/commodities/{c.id}").get_data(as_text=True)
    assert "data-detail-seasonality" in html and "data-seasonality-chart" in html
    assert html.count('data-row="season-month"') == 12
    assert "Month average" in html or "Seasonality" in html


def test_recent_observations_newest_first_with_changes(app, today):
    s = _series(points=_daily(25, end=today))
    rows = recent_observations(s.id)
    assert len(rows) == 20
    assert rows[0] == {"date": today.isoformat(), "value": 22.0, "change": 0.5, "change_pct": round(0.5 / 21.5 * 100, 2)}
    assert [r["date"] for r in rows] == sorted((r["date"] for r in rows), reverse=True)
    assert rows[-1]["change"] == 0.5   # the 20th row still has a previous point (21st)
    single = _series("ONE", [(today, 3.0)])
    assert recent_observations(single.id) == [{"date": today.isoformat(), "value": 3.0, "change": None,
                                               "change_pct": None}]


# --- page ------------------------------------------------------------------------------
def test_detail_page_shows_price_range_observations_rules_and_watchlists(client, login, viewer):
    s = _series(points=_daily(25))
    c = _commodity(s, alert_above=20.0, notes="Bakery input")
    _watchlist(s, ensure_default_workspace(), "Grains we follow")
    login(viewer)
    r = client.get(f"/commodities/{c.id}")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert f'data-commodity-detail="{c.id}"' in html and "Detail Wheat (fake)" in html
    assert "<b>22</b>" in html and "data-detail-range" in html and "5 year range" in html
    assert html.count('data-row="observation"') == 20
    assert f'data-series-id="{s.id}"' in html                         # the chart
    assert 'data-detail-alert="above"' in html and "this commodity&#39;s threshold" in html
    assert "Grains we follow" in html
    assert 'data-app="commodities"' in html and "Sign out" in html      # inside the shared layout
    assert "/edit" not in html                                         # viewers get no edit link


def test_member_sees_edit_link(client, login, member):
    c = _commodity(_series(points=_daily(3)))
    login(member)
    assert f'href="/commodities/{c.id}/edit"' in client.get(f"/commodities/{c.id}").get_data(as_text=True)


def test_detail_without_series(client, login, viewer):
    c = _commodity(None, name="Detail Butter (fake)", series_key="APU0000FAKE", series_source="BLS")
    login(viewer)
    html = client.get(f"/commodities/{c.id}").get_data(as_text=True)
    assert "data-no-series" in html and "BLS APU0000FAKE" in html and 'data-row="observation"' not in html


def test_home_links_to_detail(client, login, viewer):
    c = _commodity(_series(points=_daily(3)), watching=True)
    login(viewer)
    html = client.get("/commodities/").get_data(as_text=True)
    # test-change: the morning intelligence table also links the commodity
    assert html.count(f'href="/commodities/{c.id}"') == 3               # intel, summary, and watchlist


# --- workspace, auth, switch -----------------------------------------------------------
def test_other_workspace_commodity_is_404(client, login, viewer, make_workspace, scoped_token):
    other = make_workspace("other-ws")
    c = _commodity(_series(points=_daily(3)), workspace=other)
    login(viewer)
    assert client.get(f"/commodities/{c.id}").status_code == 404
    assert client.get(f"/api/v1/commodities/{c.id}/detail", headers=scoped_token(["commodities:read"])).status_code == 404


def test_other_workspace_rules_and_watchlists_stay_hidden(client, login, viewer, make_workspace):
    from platform_app.core.models import AlertRule
    other = make_workspace("other-ws")
    s = _series(points=_daily(3))                                       # one shared global series
    mine = _commodity(s)
    _watchlist(s, other, "Their secret list")
    _db.session.add(AlertRule(workspace_id=other.id, series_id=s.id, kind="above", threshold=99.0, name="theirs"))
    _db.session.commit()
    login(viewer)
    html = client.get(f"/commodities/{mine.id}").get_data(as_text=True)
    assert "Their secret list" not in html and "above 99.0" not in html
    assert "No watchlist in this workspace follows this series." in html


def test_auth_required(client, login, make_user):
    c = _commodity(_series(points=_daily(3)))
    r = client.get(f"/commodities/{c.id}")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert client.get(f"/api/v1/commodities/{c.id}/detail").status_code == 401
    login(make_user("nobody@test.local", None))
    assert client.get(f"/commodities/{c.id}").status_code == 403


def test_disabled_app_detail_is_404(app_with):
    on = app_with("commodities")                                        # control: answers when enabled
    c = _commodity(None)
    on.login(on.user("viewer-on@test.local", "viewer"))
    assert on.client.get(f"/commodities/{c.id}").status_code == 200
    off = app_with("demo")
    c = _commodity(None)
    off.login(off.user("owner-off@test.local", "owner"))
    assert off.client.get(f"/commodities/{c.id}").status_code == 404
    assert off.client.get(f"/api/v1/commodities/{c.id}/detail").status_code == 404


# --- API -------------------------------------------------------------------------------
def test_api_detail_with_scoped_token(client, scoped_token, today):
    s = _series(points=_daily(25, end=today))
    c = _commodity(s, alert_above=20.0, alert_below=5.0)
    _watchlist(s, ensure_default_workspace(), "Grains we follow")
    r = client.get(f"/api/v1/commodities/{c.id}/detail", headers=scoped_token(["commodities:read"], ceiling="viewer"))
    assert r.status_code == 200, r.json
    j = r.json
    assert j["commodity"]["id"] == c.id and j["series_key"] == "fake:TEST-DETAIL"
    assert j["summary"]["latest"] == 22.0 and j["alert"] == "above" and j["alert_threshold"] == 20.0
    assert j["range_5y"]["low"] == 10.0 and j["range_5y"]["high"] == 22.0 and j["range_5y"]["position_pct"] == 100.0
    assert j["seasonality"] is not None and len(j["seasonality"]["months"]) == 12
    assert j["seasonality"]["year"] == today.year
    assert len(j["recent"]) == 20 and j["recent"][0]["date"] == today.isoformat()
    assert [(x["kind"], x["threshold"], x["managed"]) for x in j["rules"]] == [("above", 20.0, True), ("below", 5.0, True)]
    assert [w["name"] for w in j["watchlists"]] == ["Grains we follow"]
    assert "workspace_id" not in j["watchlists"][0]


def test_api_detail_needs_commodities_read(client, scoped_token):
    c = _commodity(None)
    url = f"/api/v1/commodities/{c.id}/detail"
    assert client.get(url, headers=scoped_token(["series:read"])).status_code == 403
    r = client.get(url, headers=scoped_token(["commodities:read"]))
    assert r.status_code == 200 and r.json["series_key"] is None and r.json["recent"] == [] and r.json["range_5y"] is None
    assert r.json["seasonality"] is None
