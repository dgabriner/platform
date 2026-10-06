"""USDA NASS connector against recorded responses (tests/fixtures/usda). Never hits the network."""
import os
from datetime import date

import pytest

from platform_app.core.connectors import ConnectorError, NotConfigured, NotFound, Point, enabled_connectors, \
    get_connector
from platform_app.core.connectors.testing import FakeTransport

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "usda")
KEY = "fake-usda-key"
QUERY = "commodity_desc=CORN&statisticcat_desc=PRICE RECEIVED&agg_level_desc=NATIONAL&freq_desc=MONTHLY"


def fixture(name):
    return os.path.join(FIX, name)


@pytest.fixture()
def fake(app):
    t = FakeTransport()
    app.extensions["connector_transport"] = t
    app.extensions["connector_sleep"] = t.sleep
    return t


@pytest.fixture()
def usda(app):
    return get_connector("usda", {"USDA_NASS_API_KEY": KEY})


def test_usda_is_registered_and_not_configured_without_key(app):
    assert "usda" in enabled_connectors()
    assert app.config["USDA_NASS_API_KEY"] is None
    c = get_connector("usda")
    st = c.status()
    assert st["configured"] is False and "USDA_NASS_API_KEY" in st["message"]
    with pytest.raises(NotConfigured, match="set USDA_NASS_API_KEY"):
        c.fetch_series(QUERY)


def test_fetch_series_metadata(fake, usda):
    fake.add("/api/api_GET", json_file=fixture("corn_prices.json"),
             params={"commodity_desc": "CORN", "format": "JSON"})
    meta = usda.fetch_series(QUERY)
    assert meta.external_id == QUERY
    assert "CORN" in meta.title
    assert meta.units == "$ / BU"
    assert meta.frequency == "MONTHLY"
    assert fake.calls[0][2]["key"] == KEY


def test_fetch_observations_skips_suppressed(fake, usda):
    fake.add("/api/api_GET", json_file=fixture("corn_prices.json"))
    pts = usda.fetch_observations(QUERY, since=date(2026, 1, 1))
    assert pts[0] == Point(date(2026, 8, 1), 3.98)
    assert [p.date for p in pts] == [date(2026, 8, 1), date(2026, 9, 1)]


def test_empty_result_is_not_found(fake, usda):
    fake.add("/api/api_GET", json_file=fixture("empty.json"))
    with pytest.raises(NotFound, match="no rows"):
        usda.fetch_series(QUERY)


def test_bad_key_is_reported_and_redacted(fake, app):
    c = get_connector("usda", {"USDA_NASS_API_KEY": "wrongkey"})
    fake.add("/api/api_GET", json_file=fixture("error_bad_key.json"))
    with pytest.raises(ConnectorError, match="rejected USDA_NASS_API_KEY") as exc:
        c.fetch_series(QUERY)
    assert "wrongkey" not in str(exc.value)


def test_mixed_series_is_rejected(fake, usda):
    fake.add("/api/api_GET", json_file=fixture("mixed.json"))
    with pytest.raises(ConnectorError, match="mixes series"):
        usda.fetch_observations("commodity_desc=CORN")


def test_weekly_uses_week_ending(fake, usda):
    fake.add("/api/api_GET", json_file=fixture("weekly.json"))
    pts = usda.fetch_observations(
        "commodity_desc=CORN&statisticcat_desc=CONDITION&freq_desc=WEEKLY"
    )
    assert [p.date for p in pts] == [date(2026, 3, 15), date(2026, 3, 22)]
    assert pts[0].value == 65.0


def test_forecast_vintage_is_rejected(fake, usda):
    fake.add("/api/api_GET", json_file=fixture("forecast_and_final.json"))
    with pytest.raises(ConnectorError, match="annual vintage"):
        usda.fetch_observations(
            "commodity_desc=CORN&statisticcat_desc=PRODUCTION&freq_desc=ANNUAL"
        )


def test_duplicate_date_different_values_is_rejected(fake, usda):
    fake.add("/api/api_GET", json_file=fixture("duplicate_date.json"))
    with pytest.raises(ConnectorError, match="duplicate date"):
        usda.fetch_observations(
            "commodity_desc=CORN&agg_level_desc=STATE&state_alpha=IA&freq_desc=MONTHLY"
        )
