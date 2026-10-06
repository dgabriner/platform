"""FRED connector against recorded responses (tests/fixtures/fred). Never hits the network."""
import os
from datetime import date

import pytest

from platform_app import create_app
from platform_app.core.connectors import ConnectorError, NotConfigured, NotFound, Point, enabled_connectors, \
    get_connector
from platform_app.core.connectors.testing import FakeTransport

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "fred")
KEY = "fake-fred-key"


def fixture(name):
    return os.path.join(FIX, name)


@pytest.fixture()
def fake(app):
    t = FakeTransport()
    app.extensions["connector_transport"] = t
    app.extensions["connector_sleep"] = t.sleep
    return t


@pytest.fixture()
def fred(app):
    return get_connector("fred", {"FRED_API_KEY": KEY})


def test_fred_is_registered_and_not_configured_without_key(app):
    assert "fred" in enabled_connectors()
    assert app.config["FRED_API_KEY"] is None
    c = get_connector("fred")
    st = c.status()
    assert st["configured"] is False and "FRED_API_KEY" in st["message"]
    with pytest.raises(NotConfigured, match="set FRED_API_KEY"):
        c.fetch_series("DGS10")


def test_app_starts_without_key_and_reports_it(monkeypatch):
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    app = create_app("development", {"SQLALCHEMY_DATABASE_URI": "sqlite://", "FRED_API_KEY": None})
    with app.app_context():
        assert get_connector("fred").is_configured() is False


def test_fetch_series_metadata(fake, fred):
    fake.add("/fred/series", json_file=fixture("series_DGS10.json"), params={"series_id": "DGS10"})
    meta = fred.fetch_series("DGS10")
    assert meta.external_id == "DGS10"
    assert meta.title.startswith("Market Yield on U.S. Treasury Securities at 10-Year")
    assert (meta.units, meta.frequency) == ("Percent", "Daily")
    assert meta.metadata["seasonal_adjustment_short"] == "NSA"
    assert meta.metadata["source_url"] == "https://fred.stlouisfed.org/series/DGS10"
    _, url, params = fake.calls[0]
    assert url == "https://api.stlouisfed.org/fred/series"
    assert params == {"series_id": "DGS10", "api_key": KEY, "file_type": "json"}


def test_fetch_observations_skips_missing_values(fake, fred):
    fake.add("/fred/series/observations", json_file=fixture("observations_DGS10.json"),
             params={"series_id": "DGS10", "observation_start": "2026-09-25"})
    pts = fred.fetch_observations("DGS10", since=date(2026, 9, 25))
    assert pts[0] == Point(date(2026, 9, 25), 4.18)
    assert [p.date for p in pts] == [date(2026, 9, 25), date(2026, 9, 28), date(2026, 9, 29),
                                     date(2026, 10, 1), date(2026, 10, 2)]   # 09-30 was "."
    assert fake.calls[0][2]["sort_order"] == "asc"


def test_fetch_observations_pages_through_offset(fake, fred):
    fred.page_size = 2
    obs = [{"date": f"2026-01-0{i}", "value": str(i)} for i in range(1, 6)]
    for off in (0, 2, 4):
        fake.add("/fred/series/observations", params={"offset": off},
                 json_body={"count": 5, "offset": off, "limit": 2, "observations": obs[off:off + 2]})
    pts = fred.fetch_observations("X")
    assert [p.value for p in pts] == [1, 2, 3, 4, 5]
    assert [c[2]["offset"] for c in fake.calls] == ["0", "2", "4"]
    assert "observation_start" not in fake.calls[0][2]


def test_unknown_series_raises_not_found(fake, fred):
    fake.add("/fred/series", status=400, json_file=fixture("error_series_missing.json"))
    with pytest.raises(NotFound, match="does not exist"):
        fred.fetch_series("NOPE")


def test_bad_key_is_reported_and_redacted(fake, app):
    c = get_connector("fred", {"FRED_API_KEY": "wrongkey"})
    fake.add("/fred/series", status=400, json_file=fixture("error_bad_api_key.json"))
    with pytest.raises(ConnectorError, match="rejected FRED_API_KEY") as exc:
        c.fetch_series("DGS10")
    assert "wrongkey" not in str(exc.value)


def test_rate_limited_then_ok(fake, fred):
    fake.add("/fred/series", status=429, headers={"retry-after": "3"}, times=1)
    fake.add("/fred/series", json_file=fixture("series_DGS10.json"))
    assert fred.fetch_series("DGS10").units == "Percent"
    assert fake.sleeps == [3.0] and len(fake.calls) == 2
