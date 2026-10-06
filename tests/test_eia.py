"""EIA connector against recorded responses (tests/fixtures/eia). Never hits the network."""
import os
from datetime import date
from urllib.parse import quote

import pytest

from platform_app.core.connectors import ConnectorError, NotConfigured, NotFound, Point, enabled_connectors, \
    get_connector
from platform_app.core.connectors.testing import FakeTransport

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "eia")
KEY = "fake-eia-key"
SERIES = "PET.EMM_EPM0_PTE_NUS_DPG.W"
SERIES_PATH = quote(SERIES, safe="")


def fixture(name):
    return os.path.join(FIX, name)


@pytest.fixture()
def fake(app):
    t = FakeTransport()
    app.extensions["connector_transport"] = t
    app.extensions["connector_sleep"] = t.sleep
    return t


@pytest.fixture()
def eia(app):
    return get_connector("eia", {"EIA_API_KEY": KEY})


def test_eia_is_registered_and_not_configured_without_key(app):
    assert "eia" in enabled_connectors()
    assert app.config["EIA_API_KEY"] is None
    c = get_connector("eia")
    st = c.status()
    assert st["configured"] is False and "EIA_API_KEY" in st["message"]
    with pytest.raises(NotConfigured, match="set EIA_API_KEY"):
        c.fetch_series(SERIES)


def test_fetch_series_metadata(fake, eia):
    fake.add(f"/v2/seriesid/{SERIES_PATH}", json_file=fixture("seriesid_gas.json"), params={"length": "1"})
    meta = eia.fetch_series(SERIES)
    assert meta.external_id == SERIES
    assert "Gasoline" in meta.title
    assert meta.units == "$/GAL"
    assert meta.frequency == "weekly"
    assert fake.calls[0][2]["api_key"] == KEY


def test_fetch_observations_skips_null_and_sorts(fake, eia):
    fake.add(f"/v2/seriesid/{SERIES_PATH}", json_file=fixture("seriesid_gas.json"))
    pts = eia.fetch_observations(SERIES, since=date(2026, 9, 1))
    assert pts[0] == Point(date(2026, 9, 21), 3.198)
    assert [p.date for p in pts] == [date(2026, 9, 21), date(2026, 9, 28)]
    assert fake.calls[0][2]["start"] == "2026-09-01"


def test_unknown_series_raises_not_found(fake, eia):
    fake.add("/v2/seriesid/NOPE", json_file=fixture("error_not_found.json"))
    with pytest.raises(NotFound, match="does not exist"):
        eia.fetch_series("NOPE")


def test_bad_key_is_reported_and_redacted(fake, app):
    c = get_connector("eia", {"EIA_API_KEY": "wrongkey"})
    fake.add(f"/v2/seriesid/{SERIES_PATH}", status=403, json_file=fixture("error_bad_key.json"))
    with pytest.raises(ConnectorError, match="rejected EIA_API_KEY") as exc:
        c.fetch_series(SERIES)
    assert "wrongkey" not in str(exc.value)


def test_series_id_path_encodes_slashes(fake, eia):
    # quote(..., safe="") always leaves unreserved chars (including ".") alone; it must still
    # encode "/" so a series id cannot escape the path segment.
    nasty = "PET/../EMM"
    enc = quote(nasty, safe="")
    fake.add(f"/v2/seriesid/{enc}", json_file=fixture("seriesid_gas.json"), params={"length": "1"})
    eia.fetch_series(nasty)
    assert enc in fake.calls[0][1]
    assert "../" not in fake.calls[0][1]
