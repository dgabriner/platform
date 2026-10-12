"""Recorded responses with nan, inf and 1e400 are skipped and never stored.

Offline only: FakeTransport, no network. Each connector that reads an outside number
drops those values, keeps a finite neighbour, and logs the skip.
"""
import glob
import io
import logging
import math
import os
import zipfile
from datetime import date

import pytest
from sqlalchemy import select, update

from platform_app.core.connectors import ConnectorError, get_connector
from platform_app.core.connectors.archive import read_archived
from platform_app.core.connectors.cache import HttpCache
from platform_app.core.connectors.ratelimit import DbRateLimiter, RateLimit
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.connectors.xlsx_lite import read_sheet_rows
from platform_app.core.models import ConnectorRateLimit
from platform_app.core.numbers import NotFiniteError
from platform_app.core.testing import BAD_NUMBERS

FRED_KEY = "fake-fred-key"
CPI = "CUUR0000SA0"


def _finite(values):
    assert values
    assert all(isinstance(v, float) and math.isfinite(v) for v in values)
    return values


@pytest.fixture()
def fake(app):
    transport = FakeTransport()
    app.extensions["connector_transport"] = transport
    app.extensions["connector_sleep"] = transport.sleep
    return transport


def test_fred_skips_non_finite_observations(fake, app, caplog):
    body = {
        "count": 4,
        "observations": [
            {"date": "2020-01-01", "value": "nan"},
            {"date": "2020-01-02", "value": "inf"},
            {"date": "2020-01-03", "value": "1e400"},
            {"date": "2020-01-04", "value": "2.5"},
        ],
    }
    fake.add("/fred/series/observations", json_body=body)
    fred = get_connector("fred", {"FRED_API_KEY": FRED_KEY})
    with caplog.at_level(logging.WARNING, logger="platform.numbers"):
        pts = fred.fetch_observations("DGS10")
    assert _finite([p.value for p in pts]) == [2.5]
    assert "fred: skipped non-finite value" in caplog.text


def test_bls_skips_non_finite_observations(fake, app, monkeypatch, caplog):
    from platform_app.core.connectors import bls as bls_module
    monkeypatch.setattr(bls_module, "_this_year", lambda: 2026)
    body = {
        "status": "REQUEST_SUCCEEDED", "message": [],
        "Results": {"series": [{"seriesID": CPI, "data": [
            {"year": "2026", "period": "M01", "value": "nan"},
            {"year": "2026", "period": "M02", "value": "inf"},
            {"year": "2026", "period": "M03", "value": "1e400"},
            {"year": "2026", "period": "M04", "value": "3.5"},
        ]}]},
    }
    fake.add(f"/publicAPI/v1/timeseries/data/{CPI}", json_body=body)
    with caplog.at_level(logging.WARNING, logger="platform.numbers"):
        pts = get_connector("bls").fetch_observations(CPI, since=date(2026, 1, 1))
    assert _finite([p.value for p in pts]) == [3.5]
    assert [p.date for p in pts] == [date(2026, 4, 1)]
    assert "bls: skipped non-finite value" in caplog.text


def test_eia_skips_non_finite_observations(fake, app, caplog):
    body = {"response": {"total": 4, "data": [
        {"period": "2020-01-01", "value": "nan"},
        {"period": "2020-02-01", "value": "inf"},
        {"period": "2020-03-01", "value": "1e400"},
        {"period": "2020-04-01", "value": "2.25"},
    ]}}
    fake.add("/v2/seriesid/X", json_body=body)
    eia = get_connector("eia", {"EIA_API_KEY": "fake-eia-key"})
    with caplog.at_level(logging.WARNING, logger="platform.numbers"):
        pts = eia.fetch_observations("X")
    assert _finite([p.value for p in pts]) == [2.25]
    assert "eia: skipped non-finite value" in caplog.text


def test_tiingo_skips_non_finite_observations(fake, app, caplog):
    body = [
        {"date": "2020-01-01", "adjClose": "nan"},
        {"date": "2020-01-02", "adjClose": "inf"},
        {"date": "2020-01-03", "adjClose": "1e400"},
        {"date": "2020-01-06", "adjClose": 9.5},
    ]
    fake.add("/tiingo/daily/AAPL/prices", json_body=body)
    tiingo = get_connector("tiingo", {"TIINGO_API_KEY": "fake-tiingo-token"})
    with caplog.at_level(logging.WARNING, logger="platform.numbers"):
        pts = tiingo.fetch_observations("AAPL")
    assert _finite([p.value for p in pts]) == [9.5]
    assert "tiingo: skipped non-finite value" in caplog.text


def _usda_row(month, value):
    return {
        "commodity_desc": "CORN", "statisticcat_desc": "PRICE RECEIVED",
        "agg_level_desc": "NATIONAL", "freq_desc": "MONTHLY", "year": "2026",
        "reference_period_desc": month, "Value": value, "unit_desc": "$ / BU",
        "short_desc": "CORN, GRAIN - PRICE RECEIVED, MEASURED IN $ / BU",
        "domain_desc": "TOTAL", "state_alpha": "US",
    }


def test_usda_skips_non_finite_observations(fake, app, caplog):
    body = {"data": [
        _usda_row("JAN", "nan"), _usda_row("FEB", "inf"), _usda_row("MAR", "1e400"),
        _usda_row("APR", "4.25"),
    ]}
    fake.add("/api/api_GET", json_body=body)
    usda = get_connector("usda", {"USDA_NASS_API_KEY": "fake-usda-key"})
    query = "commodity_desc=CORN&statisticcat_desc=PRICE RECEIVED&agg_level_desc=NATIONAL&freq_desc=MONTHLY"
    with caplog.at_level(logging.WARNING, logger="platform.numbers"):
        pts = usda.fetch_observations(query)
    assert _finite([p.value for p in pts]) == [4.25]
    assert "usda: skipped non-finite value" in caplog.text


def _xlsx(sheet_xml, sheet_name="Monthly Prices"):
    workbook = (
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{sheet_name}" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="x" Target="worksheets/sheet1.xml"/></Relationships>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


def _inline(ref, text):
    return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'


def test_pinksheet_skips_non_finite_cells(fake, app, caplog):
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1">' + _inline("A1", "Date") + _inline("B1", "CRUDE_BRENT") + _inline("C1", "CRUDE_WTI") + "</row>"
        '<row r="2">' + _inline("A2", "2020-01-01") + _inline("B2", "nan") + _inline("C2", "1.5") + "</row>"
        '<row r="3">' + _inline("A3", "2020-02-01") + _inline("B3", "inf") + _inline("C3", "1e400") + "</row>"
        '<row r="4">' + _inline("A4", "2020-03-01") + _inline("B4", "70.5") + _inline("C4", "2.5") + "</row>"
        "</sheetData></worksheet>"
    )
    url = "https://thedocs.worldbank.org/monthly.xlsx"
    fake.add("/monthly.xlsx", body=_xlsx(sheet))
    pink = get_connector("pinksheet", {"PINKSHEET_WORKBOOK_URL": url})
    with caplog.at_level(logging.WARNING, logger="platform.connectors"):
        brent = pink.fetch_observations("CRUDE_BRENT")
        wti = pink.fetch_observations("CRUDE_WTI")
    assert _finite([p.value for p in brent]) == [70.5]
    assert _finite([p.value for p in wti]) == [1.5, 2.5]
    assert "pinksheet: skipped non-finite observation" in caplog.text


def test_xlsx_skips_non_finite_numeric_cells(caplog):
    cells = "".join(
        f'<c r="{col}1"><v>{value}</v></c>'
        for col, value in (("A", "nan"), ("B", "inf"), ("C", "1e400"), ("D", "1.5"))
    )
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData><row r=\"1\">{cells}</row></sheetData></worksheet>"
    )
    with caplog.at_level(logging.WARNING, logger="platform.connectors"):
        rows = read_sheet_rows(_xlsx(sheet, sheet_name="S"))
    assert rows == [[None, None, None, 1.5]]
    assert "xlsx: skipped non-finite cell" in caplog.text


def test_archive_keeps_non_finite_json_as_text(fake, app, tmp_path):
    app.config.update(CONNECTOR_RAW_ARCHIVE=True, CONNECTOR_RAW_ARCHIVE_DIR=str(tmp_path))
    body = b'{"price": NaN, "chg": Infinity, "big": 1e400, "ok": 1.5}'
    fake.add("/fred/series", body=body)
    fred = get_connector("fred", {"FRED_API_KEY": FRED_KEY})
    with pytest.raises(ConnectorError):
        fred.fetch_series("NOPE")
    files = glob.glob(os.path.join(str(tmp_path), "**", "*.json.gz"), recursive=True)
    assert len(files) == 1
    record = read_archived(files[0])
    assert isinstance(record["body"], str)
    assert "NaN" in record["body"] and "Infinity" in record["body"] and "1e400" in record["body"]

    def _walk(value):
        if isinstance(value, float):
            assert math.isfinite(value)
        elif isinstance(value, dict):
            for item in value.values():
                _walk(item)
        elif isinstance(value, list):
            for item in value:
                _walk(item)

    _walk(record)


def test_http_timeout_and_retry_after_stay_finite(fake, app):
    app.config["CONNECTOR_HTTP_TIMEOUT"] = "nan"
    fred = get_connector("fred", {"FRED_API_KEY": FRED_KEY})
    with pytest.raises(NotFiniteError):
        fred.fetch_series("X")
    assert fake.calls == []

    app.config["CONNECTOR_HTTP_TIMEOUT"] = 30
    fake.add("/fred/series", status=429, headers={"retry-after": "1e400"}, times=1)
    fake.add("/fred/series", status=429, headers={"retry-after": "inf"}, times=1)
    fake.add("/fred/series", json_body={"seriess": [{"id": "X", "title": "X", "units": "USD", "frequency": "Daily"}]})
    assert fred.fetch_series("X").units == "USD"
    assert fake.sleeps == [1.0, 2.0]
    assert all(math.isfinite(s) and s <= 60 for s in fake.sleeps)


def test_cache_ttl_refuses_non_finite():
    for bad in ("nan", "inf", "1e400"):
        with pytest.raises(NotFiniteError):
            HttpCache(None, "fred", bad, 1000)
    cache = HttpCache(None, "fred", 10, 1000)
    assert cache.ttl == 10.0 and math.isfinite(cache.ttl)


def test_rate_limit_skips_non_finite_timestamps(app, db, caplog):
    now = 1_700_000_000.0
    lim = DbRateLimiter("finite_rl", RateLimit(5, 60), db.engine, clock=lambda: now, sleep=lambda _s: None)
    assert lim.acquire() == 0.0
    table = ConnectorRateLimit.__table__
    with db.engine.begin() as conn:
        conn.execute(update(table).where(table.c.connector == "finite_rl").values(
            calls=["nan", "inf", "1e400", now]))
    with caplog.at_level(logging.WARNING, logger="platform.connectors"):
        assert lim.acquire() == 0.0
    with db.engine.connect() as conn:
        stored = conn.execute(select(table.c.calls).where(table.c.connector == "finite_rl")).scalar()
    assert stored
    assert all(isinstance(item, float) and math.isfinite(item) for item in stored)
    assert "skipped non-finite" in caplog.text


def test_bad_numbers_are_the_shared_refusal_list():
    assert {"nan", "inf", "1e400"} <= set(BAD_NUMBERS)
