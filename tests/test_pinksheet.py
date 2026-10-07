"""Pink Sheet connector against the trimmed xlsx fixture. Never hits the network."""
import os
from datetime import date

import pytest

from platform_app.core.connectors import NotFound, Point, enabled_connectors, get_connector
from platform_app.core.connectors.pinksheet import SERIES, parse_monthly_workbook
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.data.refresh import add_series, refresh_series
from platform_app.core.models import Observation

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "pinksheet", "monthly_sample.xlsx")
PATH = "/en/doc/pinksheet/CMO-Historical-Data-Monthly.xlsx"
URL = f"https://thedocs.worldbank.org{PATH}"


@pytest.fixture()
def fake(app):
    t = FakeTransport()
    app.extensions["connector_transport"] = t
    app.extensions["connector_sleep"] = t.sleep
    with open(FIX, "rb") as fh:
        body = fh.read()
    t.add(PATH, body=body, headers={"content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"})
    return t


@pytest.fixture()
def pink(app):
    return get_connector("pinksheet", {"PINKSHEET_WORKBOOK_URL": URL})


def test_pinksheet_registered_and_configured_without_key(app):
    assert "pinksheet" in enabled_connectors()
    c = get_connector("pinksheet")
    st = c.status()
    assert st["configured"] is True and st["env_key"] is None
    assert c.is_configured() is True


def test_parse_fixture_has_known_series():
    with open(FIX, "rb") as fh:
        catalog = parse_monthly_workbook(fh.read())
    assert set(catalog) == set(SERIES)          # the fixture carries every known column
    assert "CRUDE_BRENT" in catalog
    assert len(catalog["CRUDE_BRENT"]) == 30
    assert catalog["CRUDE_BRENT"][0].date == date(2023, 1, 1)
    assert catalog["CRUDE_BRENT"][-1].date == date(2025, 6, 1)


def test_fetch_series_and_observations(fake, pink):
    meta = pink.fetch_series("CRUDE_BRENT")
    assert meta.external_id == "CRUDE_BRENT"
    assert "Brent" in meta.title
    assert meta.units == "USD/bbl" and meta.frequency == "Monthly"
    pts = pink.fetch_observations("CRUDE_BRENT")
    assert len(pts) == 30 and pts[0] == Point(date(2023, 1, 1), pts[0].value)
    since = date(2025, 1, 1)
    recent = pink.fetch_observations("CRUDE_BRENT", since=since)
    assert all(p.date >= since for p in recent) and len(recent) == 6
    assert len(fake.calls) == 1  # one workbook download shared


def test_unknown_series_not_found(fake, pink):
    with pytest.raises(NotFound, match="unknown series"):
        pink.fetch_series("NOPE")


def test_refresh_stores_monthly_history(app, db, fake, pink):
    s, created, _ = add_series("pinksheet", "WHEAT_US_HRW", fetch_metadata=False)
    assert created
    # Point the connector URL through config used by refresh
    app.config["PINKSHEET_WORKBOOK_URL"] = URL
    run = refresh_series(s, trigger="test")
    assert run.status == "ok" and run.rows_upserted == 30
    n = db.session.execute(db.select(db.func.count(Observation.id)).filter_by(
        series_id=s.id)).scalar()
    assert n == 30
    # Second refresh of another series reuses in-connector cache only within one instance;
    # a new refresh_series builds a new connector, so FakeTransport answers again.
    s2, _, _ = add_series("pinksheet", "NGAS_US", fetch_metadata=False)
    run2 = refresh_series(s2, trigger="test")
    assert run2.status == "ok" and run2.rows_upserted == 30


def test_parse_rows_real_layout_titles_and_wb_periods():
    """The live workbook has title rows above a long-name header and 1960M01 periods."""
    from platform_app.core.connectors.pinksheet import parse_rows
    rows = [
        ["World Bank Commodity Price Data (The Pink Sheet)"],
        ["Monthly prices in nominal US dollars"],
        [],
        [None, "Crude oil, Brent", "Wheat, US HRW", "Iron ore, cfr spot", "Urea ", "Unknown thing"],
        [None, "($/bbl)", "($/mt)", "($/dmt)", "($/mt)", "($/x)"],
        ["2024M11", 73.4, 230.1, 102.0, 340.0, 1.0],
        ["2024M12", 73.9, "..", 104.5, 355.5, 2.0],
        ["notes", None, None, None, None, None],
    ]
    out = parse_rows(rows)
    assert set(out) == {"CRUDE_BRENT", "WHEAT_US_HRW", "IRON_ORE", "UREA_EE_BULK"}
    assert [p.date for p in out["CRUDE_BRENT"]] == [date(2024, 11, 1), date(2024, 12, 1)]
    assert [p.value for p in out["WHEAT_US_HRW"]] == [230.1]     # ".." skipped


def test_parse_rows_without_known_header_raises():
    from platform_app.core.connectors import ConnectorError
    from platform_app.core.connectors.pinksheet import parse_rows
    with pytest.raises(ConnectorError, match="no header row"):
        parse_rows([["Date", "Mystery"], ["2024-01-01", 1.0]])


def test_malformed_download_is_a_permanent_connector_error(app, pink):
    """A broken workbook is ConnectorError (not RetryableError), so the HTTP client never retries."""
    from platform_app.core.connectors import ConnectorError, RetryableError
    t = FakeTransport()
    app.extensions["connector_transport"] = t
    app.extensions["connector_sleep"] = t.sleep
    t.add(PATH, body=b"PK\x03\x04 definitely not a workbook")
    with pytest.raises(ConnectorError, match="unreadable workbook") as exc:
        pink.fetch_series("CRUDE_BRENT")
    assert not isinstance(exc.value, RetryableError) and len(t.calls) == 1


def test_default_url_is_current_edition():
    from platform_app.core.connectors.pinksheet import DEFAULT_WORKBOOK_URL
    assert "74e8be41ceb20fa0da750cda2f6b9e4e-0050012026" in DEFAULT_WORKBOOK_URL
    assert DEFAULT_WORKBOOK_URL.startswith("https://thedocs.worldbank.org/")


@pytest.mark.parametrize("url", [
    "http://thedocs.worldbank.org/en/doc/x/CMO.xlsx",            # not https
    "https://evil.example/CMO.xlsx",                              # host not allowlisted
    "https://thedocs.worldbank.org.evil.example/CMO.xlsx",        # suffix trick
    "https://user:pw@thedocs.worldbank.org/CMO.xlsx",             # credentials in URL
    "file:///etc/passwd",
])
def test_workbook_url_must_be_https_on_allowlisted_host(app, url):
    from platform_app.core.connectors import ConnectorError
    t = FakeTransport()
    app.extensions["connector_transport"] = t
    c = get_connector("pinksheet", {"PINKSHEET_WORKBOOK_URL": url})
    with pytest.raises(ConnectorError, match="must be https"):
        c.fetch_series("CRUDE_BRENT")
    assert t.calls == []                                          # refused before any request
