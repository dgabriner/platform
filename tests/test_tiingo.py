"""Tiingo connector against recorded responses (tests/fixtures/tiingo). Never hits the network."""
import os
from datetime import date

import pytest

from platform_app.core.connectors import ConnectorError, NotConfigured, NotFound, Point, enabled_connectors, \
    get_connector
from platform_app.core.connectors.testing import FakeTransport

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "tiingo")
KEY = "fake-tiingo-token"


def fixture(name):
    return os.path.join(FIX, name)


@pytest.fixture()
def fake(app):
    t = FakeTransport()
    app.extensions["connector_transport"] = t
    app.extensions["connector_sleep"] = t.sleep
    return t


@pytest.fixture()
def tiingo(app):
    return get_connector("tiingo", {"TIINGO_API_KEY": KEY})


def test_tiingo_is_registered_and_not_configured_without_key(app):
    assert "tiingo" in enabled_connectors()
    assert app.config["TIINGO_API_KEY"] is None
    c = get_connector("tiingo")
    st = c.status()
    assert st["configured"] is False and "TIINGO_API_KEY" in st["message"]
    with pytest.raises(NotConfigured, match="set TIINGO_API_KEY"):
        c.fetch_series("AAPL")


def test_fetch_series_metadata(fake, tiingo):
    fake.add("/tiingo/daily/AAPL", json_file=fixture("meta_AAPL.json"))
    meta = tiingo.fetch_series("aapl")
    assert meta.external_id == "AAPL"
    assert meta.title == "Apple Inc"
    assert meta.units == "USD"
    assert meta.frequency == "Daily"
    assert fake.calls[0][2]["token"] == KEY


def test_fetch_observations_uses_adj_close_then_close(fake, tiingo):
    fake.add("/tiingo/daily/AAPL/prices", json_file=fixture("prices_AAPL.json"),
             params={"startDate": "2026-09-30"})
    pts = tiingo.fetch_observations("AAPL", since=date(2026, 9, 30))
    assert pts[0] == Point(date(2026, 9, 30), 228.5)
    assert [p.value for p in pts] == [228.5, 230.2, 229.1]  # last row falls back to close


def test_unknown_ticker_raises_not_found(fake, tiingo):
    fake.add("/tiingo/daily/NOPE", status=404, json_file=fixture("error_not_found.json"))
    with pytest.raises(NotFound, match="not found"):
        tiingo.fetch_series("NOPE")


def test_bad_token_is_reported_and_redacted(fake, app):
    c = get_connector("tiingo", {"TIINGO_API_KEY": "wrongtoken"})
    fake.add("/tiingo/daily/AAPL", status=401, json_body={"detail": "Invalid token wrongtoken"})
    with pytest.raises(ConnectorError, match="rejected TIINGO_API_KEY") as exc:
        c.fetch_series("AAPL")
    assert "wrongtoken" not in str(exc.value)


def test_invalid_ticker_rejected(tiingo):
    with pytest.raises(NotFound, match="must match"):
        tiingo.fetch_series("../etc")
    with pytest.raises(NotFound, match="must match"):
        tiingo.fetch_series("THIS_TICKER_IS_WAY_TOO_LONG")
