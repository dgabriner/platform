"""BLS connector against recorded responses (tests/fixtures/bls). Never hits the network."""
import glob
import json
import logging
import os
import urllib.parse
from datetime import date

import pytest
from sqlalchemy import select

from platform_app.core.connectors import (
    BudgetExhausted, ConnectorError, NotFound, Point, enabled_connectors, get_connector,
)
from platform_app.core.connectors import bls as bls_module
from platform_app.core.connectors.archive import read_archived
from platform_app.core.connectors.bls import parse_points, period_date
from platform_app.core.connectors.budget import used_today
from platform_app.core.connectors.cache import key_forms
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.data.refresh import add_series, refresh_series
from platform_app.core.models import HttpCacheEntry, IngestRun, Observation

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "bls")
CPI = "CUUR0000SA0"
AHE = "CES0500000003"
V1 = "https://api.bls.gov/publicAPI/v1/timeseries/data"
V2 = "https://api.bls.gov/publicAPI/v2/timeseries/data"
KEY = "fake-bls-key"
ODD_KEY = "b1s/k+y&x=1 50%?#"   # raw, quote() and quote_plus() forms all differ


def fixture(name):
    return os.path.join(FIX, name)


@pytest.fixture()
def fake(app):
    t = FakeTransport()
    app.extensions["connector_transport"] = t
    app.extensions["connector_sleep"] = t.sleep
    return t


@pytest.fixture()
def this_year(monkeypatch):
    monkeypatch.setattr(bls_module, "_this_year", lambda: 2026)


# --- registry, configuration, budget ------------------------------------------------------
def test_registered_and_configured_without_a_key(app):
    assert "bls" in enabled_connectors()
    assert app.config["BLS_API_KEY"] is None
    c = get_connector("bls")
    st = c.status()
    assert c.is_configured() and st["configured"] is True
    assert st["api_version"] == "v1" and "without a key" in st["message"]
    assert st["daily_budget"] == 25 and c.budget_limit == 25 and c.max_years == 10
    assert st["auth"] == "query:registrationkey" and st["env_key"] == "BLS_API_KEY"
    assert "https://www.bls.gov/developers/termsOfService.htm" in st["license_note"]
    assert st["rate_limit"] == "40 per 10s" and st["cache_ttl"] == 3600


def test_with_a_key_uses_v2_and_the_registered_budget(app):
    c = get_connector("bls", {"BLS_API_KEY": f"  {KEY}  "})
    st = c.status()
    assert c.api_version == "v2" and c.api_url == V2 and c.max_years == 20
    assert st["daily_budget"] == 500 and "v2" in st["message"]
    assert KEY not in json.dumps(st)


def test_daily_budget_override_wins_over_the_tier(app):
    assert get_connector("bls", {"CONNECTOR_DAILY_BUDGETS": {"bls": 10}}).budget_limit == 10
    assert get_connector("bls", {"BLS_API_KEY": KEY, "CONNECTOR_DAILY_BUDGETS": {"bls": None}}).budget_limit is None
    assert get_connector("bls", {"CONNECTOR_DAILY_BUDGETS": {"fred": 5}}).budget_limit == 25


# --- pure parsing -------------------------------------------------------------------------
@pytest.mark.parametrize("year,period,expected", [
    ("2026", "M01", date(2026, 1, 1)), ("2026", "M12", date(2026, 12, 1)),
    ("2025", "Q01", date(2025, 1, 1)), ("2025", "Q04", date(2025, 10, 1)),
    ("2025", "S01", date(2025, 1, 1)), ("2025", "S02", date(2025, 7, 1)),
    ("2024", "A01", date(2024, 1, 1)),
    ("2025", "M13", None), ("2025", "Q05", None), ("2025", "S03", None),
])
def test_period_date(year, period, expected):
    assert period_date(year, period) == expected


@pytest.mark.parametrize("year,period", [("2025", "M14"), ("2025", "W01"), ("2025", ""), ("20x5", "M01"),
                                         (None, "M01"), ("2025", "A02")])
def test_period_date_refuses_unknown_periods(year, period):
    with pytest.raises(ConnectorError, match="BLS: unknown period|BLS: unreadable year"):
        period_date(year, period)


def test_parse_points_skips_dashes_and_annual_averages_and_sorts():
    rows = [{"year": "2025", "period": "M13", "value": "321.480"},
            {"year": "2025", "period": "M02", "value": "319.082"},
            {"year": "2025", "period": "M10", "value": "-"},
            {"year": "2025", "period": "M01", "value": "1,317.671"}]
    assert parse_points(rows) == [Point(date(2025, 1, 1), 1317.671), Point(date(2025, 2, 1), 319.082)]


@pytest.mark.parametrize("rows", [
    "nope", [["2025", "M01"]], [{"year": "2025", "period": "M01", "value": "abc"}],
    [{"year": "2025", "period": "M01", "value": "1"}, {"year": "2025", "period": "M01", "value": "2"}],
])
def test_parse_points_refuses_bad_rows(rows):
    with pytest.raises(ConnectorError):
        parse_points(rows)


# --- no key: v1 ---------------------------------------------------------------------------
def test_fetch_series_without_a_key_uses_v1_and_sends_no_key(fake, app):
    fake.add(f"/publicAPI/v1/timeseries/data/{CPI}", json_file=fixture("v1_CUUR0000SA0.json"))
    meta = get_connector("bls").fetch_series(CPI)
    assert fake.calls == [("GET", f"{V1}/{CPI}", {})]           # no registrationkey, no catalog
    assert meta.external_id == CPI and meta.title == CPI          # v1 has no catalog
    assert meta.frequency == "Monthly" and meta.units == ""
    assert meta.metadata == {"source_url": f"https://data.bls.gov/timeseries/{CPI}", "api_version": "v1"}


def test_fetch_observations_since_uses_year_windows(fake, app, this_year):
    fake.add(f"/publicAPI/v1/timeseries/data/{CPI}", json_file=fixture("v1_CUUR0000SA0_2025_2026.json"),
             params={"startyear": "2025", "endyear": "2026"})
    pts = get_connector("bls").fetch_observations(CPI, since=date(2025, 9, 1))
    assert fake.calls == [("GET", f"{V1}/{CPI}", {"startyear": "2025", "endyear": "2026"})]
    assert pts[0] == Point(date(2025, 9, 1), 324.8)
    assert date(2025, 10, 1) not in {p.date for p in pts}       # "-": not collected
    assert pts[-1] == Point(date(2026, 8, 1), 330.519)
    assert [p.date for p in pts] == sorted(p.date for p in pts) and len(pts) == 11   # 3 of 2025 + 8 of 2026


def test_v1_windows_are_at_most_ten_years(fake, app, this_year):
    fake.add(f"/publicAPI/v1/timeseries/data/{CPI}", json_body={
        "status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": [{"seriesID": CPI, "data": []}]}})
    get_connector("bls").fetch_observations(CPI, since=date(2001, 6, 1))
    assert [(c[2]["startyear"], c[2]["endyear"]) for c in fake.calls] == [
        ("2001", "2010"), ("2011", "2020"), ("2021", "2026")]


# --- with a key: v2 -----------------------------------------------------------------------
def test_fetch_series_with_a_key_uses_v2_registrationkey_and_catalog(fake, app):
    fake.add(f"/publicAPI/v2/timeseries/data/{CPI}", json_file=fixture("v2_catalog_CUUR0000SA0.json"),
             params={"registrationkey": KEY, "catalog": "true"})
    meta = get_connector("bls", {"BLS_API_KEY": KEY}).fetch_series(CPI)
    assert fake.calls[0][1] == f"{V2}/{CPI}" and fake.calls[0][2] == {"catalog": "true", "registrationkey": KEY}
    assert meta.title.startswith("All items in U.S. city average")
    assert meta.frequency == "Monthly" and meta.units == "All items"
    assert meta.metadata["seasonality"] == "Not Seasonally Adjusted" and meta.metadata["api_version"] == "v2"
    assert meta.metadata["survey_abbreviation"] == "CU"


def test_all_history_walks_back_twenty_year_windows_until_empty(fake, app, this_year):
    for start, end in (("2007", "2026"), ("1987", "2006"), ("1967", "1986")):
        fake.add(f"/publicAPI/v2/timeseries/data/{AHE}", json_file=fixture(f"v2_{AHE}_{start}_{end}.json"),
                 params={"startyear": start, "endyear": end, "registrationkey": KEY})
    pts = get_connector("bls", {"BLS_API_KEY": KEY}).fetch_observations(AHE)
    assert [c[2]["startyear"] for c in fake.calls] == ["2007", "1987", "1967"]   # stopped at the empty window
    assert pts[0] == Point(date(2006, 3, 1), 20.04) and pts[-1] == Point(date(2026, 8, 1), 37.10)
    assert len(pts) == 8


# --- errors -------------------------------------------------------------------------------
def test_unknown_series_raises_not_found(fake, app):
    fake.add("/publicAPI/v1/timeseries/data/CUUR0000XXXX", json_file=fixture("error_series_does_not_exist.json"))
    with pytest.raises(NotFound, match="Series does not exist"):
        get_connector("bls").fetch_series("CUUR0000XXXX")


def test_invalid_series_not_processed_raises_not_found(fake, app, this_year):
    """BLS answers some unknown ids with REQUEST_NOT_PROCESSED and "Invalid Series": NotFound, not ConnectorError."""
    fake.add("/publicAPI/v1/timeseries/data/CUUR0000XXXX", json_file=fixture("error_invalid_series.json"))
    with pytest.raises(NotFound, match="Invalid Series"):
        get_connector("bls").fetch_series("CUUR0000XXXX")
    with pytest.raises(NotFound, match="Invalid Series"):
        get_connector("bls").fetch_observations("CUUR0000XXXX", since=date(2026, 1, 1))
    fake.add("/publicAPI/v2/timeseries/data/CUUR0000XXXX", json_file=fixture("error_invalid_series.json"))
    with pytest.raises(NotFound, match="Invalid Series"):
        get_connector("bls", {"BLS_API_KEY": KEY}).fetch_series("CUUR0000XXXX")


def test_invalid_series_answer_stays_cached(app, db, fake):
    fake.add("/publicAPI/v1/timeseries/data/CUUR0000XXXX", json_file=fixture("error_invalid_series.json"))
    c = get_connector("bls")
    for _ in range(2):
        with pytest.raises(NotFound):
            c.fetch_series("CUUR0000XXXX")
    assert len(fake.calls) == 1 and c.client.cache_hits == 1


def test_key_word_in_series_id_is_not_a_key_error(fake, app):
    fake.add("/publicAPI/v1/timeseries/data/CUUR0000KEY", json_body={
        "status": "REQUEST_NOT_PROCESSED", "message": ["Invalid Series for Series CUUR0000KEY"], "Results": {}})
    with pytest.raises(NotFound, match="Invalid Series"):
        get_connector("bls").fetch_series("CUUR0000KEY")
    # Hyphenated ids such as X-KEY used to match the old loose "key" word check.
    fake.add("/publicAPI/v1/timeseries/data/X-KEY", json_body={
        "status": "REQUEST_NOT_PROCESSED", "message": ["Invalid Series for Series X-KEY"], "Results": {}})
    with pytest.raises(NotFound, match="Invalid Series"):
        get_connector("bls").fetch_series("X-KEY")


def test_loose_key_wording_is_not_a_key_error(fake, app):
    """Only BLS's own phrase counts as a bad key; a stray "key" in the message does not."""
    fake.add("/publicAPI/v1/timeseries/data/CUUR0000SA1", json_body={
        "status": "REQUEST_NOT_PROCESSED", "Results": {},
        "message": ["Invalid Series for Series CUUR0000SA1. Check the key series list."]})
    with pytest.raises(NotFound, match="Invalid Series"):
        get_connector("bls").fetch_series("CUUR0000SA1")
    fake.add("/publicAPI/v1/timeseries/data/CUUR0000SA2", json_body={
        "status": "REQUEST_NOT_PROCESSED", "Results": {}, "message": ["Missing key; try again"]})
    with pytest.raises(ConnectorError, match="did not process") as exc:
        get_connector("bls").fetch_series("CUUR0000SA2")
    assert not isinstance(exc.value, NotFound) and "rejected BLS_API_KEY" not in str(exc.value)


def test_key_error_wins_over_invalid_series_and_is_not_cached(app, db, fake):
    """Key before NotFound: NotFound is cached, so a bad key must never be stored as a missing series."""
    path = "/publicAPI/v2/timeseries/data/X-KEY"
    fake.add(path, json_body={"status": "REQUEST_NOT_PROCESSED", "Results": {}, "message": [
        "Invalid Series for Series X-KEY", "The key provided by the User is invalid."]}, times=2)
    c = get_connector("bls", {"BLS_API_KEY": KEY})
    for _ in range(2):
        with pytest.raises(ConnectorError, match="rejected BLS_API_KEY") as exc:
            c.fetch_series("X-KEY")
        assert not isinstance(exc.value, NotFound)
    assert len(fake.calls) == 2 and c.client.cache_hits == 0   # dropped from the cache each time
    with db.engine.connect() as conn:
        assert conn.execute(select(HttpCacheEntry.__table__)).all() == []


def test_refresh_of_an_invalid_series_is_stored_not_retried(app, db, fake):
    """As NotFound the run is stored as an error but never raised (a ConnectorError would be retried)."""
    fake.add("/publicAPI/v1/timeseries/data/CUUR0000XXXX", json_file=fixture("error_invalid_series.json"))
    with pytest.raises(NotFound, match="Invalid Series"):
        add_series("bls", "CUUR0000XXXX")
    s, _, _ = add_series("bls", "CUUR0000XXXX", fetch_metadata=False)
    run = refresh_series(s, trigger="test", raise_errors=True)   # NotFound: stored, not raised
    assert run.status == "error" and run.error.startswith("NotFound:") and "Invalid Series" in run.error


@pytest.mark.parametrize("bad", ["", "  ", "cuur0000sa0", "CUUR/../SA0", "CPI?x=1"])
def test_malformed_series_id_raises_not_found_without_a_request(fake, app, bad):
    with pytest.raises(NotFound, match="not a BLS series id"):
        get_connector("bls").fetch_series(bad)
    with pytest.raises(NotFound):
        get_connector("bls").fetch_observations(bad)
    assert fake.calls == []


def test_hash_in_series_id_is_path_encoded(fake, app):
    fake.add("/publicAPI/v1/timeseries/data/AB%23123", json_body={
        "status": "REQUEST_SUCCEEDED", "message": [],
        "Results": {"series": [{"seriesID": "AB#123", "data": [{"year": "2025", "period": "A01", "value": "4"}]}]}})
    meta = get_connector("bls").fetch_series("AB#123")
    assert meta.frequency == "Annual" and fake.calls[0][1].endswith("/AB%23123")


def test_empty_recent_data_is_not_found(fake, app):
    fake.add(f"/publicAPI/v1/timeseries/data/{CPI}", json_body={
        "status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": [{"seriesID": CPI, "data": []}]}})
    with pytest.raises(NotFound, match="no recent data"):
        get_connector("bls").fetch_series(CPI)


@pytest.mark.parametrize("body,match", [
    ({"status": "REQUEST_SUCCEEDED", "message": []}, "no Results.series"),
    ({"status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": "x"}}, "no Results.series"),
    ({"status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": [{"seriesID": "OTHER", "data": []}]}},
     "missing from the response"),
    ({"status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": [{"seriesID": CPI}]}}, "no data list"),
    ({"status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": [{"seriesID": CPI, "data": [
        {"year": "2025", "period": "M01", "value": "n/a?"}]}]}}, "unreadable observation"),
    ({"status": "SOMETHING_ELSE", "message": ["hm"]}, "unexpected status"),
    ({"status": "REQUEST_NOT_PROCESSED", "message": ["Server busy"]}, "did not process"),
    ([1, 2, 3], "BLS error"),
])
def test_bad_payloads_raise_connector_error(fake, app, this_year, body, match):
    fake.add(f"/publicAPI/v1/timeseries/data/{CPI}", json_body=body)
    with pytest.raises(ConnectorError, match=match) as exc:
        get_connector("bls").fetch_observations(CPI, since=date(2026, 1, 1))
    assert not isinstance(exc.value, (NotFound, BudgetExhausted))


def test_non_json_and_http_errors_raise_connector_error(fake, app):
    fake.add(f"/publicAPI/v1/timeseries/data/{CPI}", body=b"<html>maintenance</html>", times=1)
    with pytest.raises(ConnectorError, match="not JSON"):
        get_connector("bls").fetch_series(CPI)
    fake.add(f"/publicAPI/v1/timeseries/data/{CPI}", status=400, json_body={"error": "bad request"}, times=1)
    with pytest.raises(ConnectorError, match="HTTP 400"):
        get_connector("bls").fetch_series(CPI)
    fake.add(f"/publicAPI/v1/timeseries/data/{CPI}", status=404, body=b"{}", times=1)
    with pytest.raises(NotFound):
        get_connector("bls").fetch_series(CPI)


def test_bad_key_is_reported_and_redacted(fake, app):
    c = get_connector("bls", {"BLS_API_KEY": ODD_KEY})
    fake.add(f"/publicAPI/v2/timeseries/data/{CPI}", json_file=fixture("error_bad_key.json"), times=1)
    with pytest.raises(ConnectorError, match="rejected BLS_API_KEY"):
        c.fetch_series(CPI)
    echoed = {"status": "REQUEST_NOT_PROCESSED", "Results": {},
              "message": [f"The key {ODD_KEY} ({urllib.parse.quote_plus(ODD_KEY)}) provided by the User is invalid."]}
    fake.add(f"/publicAPI/v2/timeseries/data/{CPI}", json_body=echoed, times=1)
    with pytest.raises(ConnectorError, match="rejected BLS_API_KEY") as exc:
        c.fetch_series(CPI)
    for form in key_forms(ODD_KEY):
        assert form not in str(exc.value)
    fake.add(f"/publicAPI/v2/timeseries/data/{CPI}", status=403, body=f"forbidden {ODD_KEY}".encode(), times=1)
    with pytest.raises(ConnectorError, match="rejected BLS_API_KEY") as exc:
        c.fetch_series(CPI)
    assert ODD_KEY not in str(exc.value)


def test_errors_sent_as_http_200_are_not_left_in_the_cache(app, db, fake, this_year):
    """BLS answers errors with HTTP 200; the cached copy is dropped so the next call asks again."""
    path = f"/publicAPI/v1/timeseries/data/{CPI}"
    fake.add(path, json_file=fixture("error_daily_threshold.json"), times=1)
    fake.add(path, body=b"<html>maintenance</html>", times=1)
    fake.add(path, json_body={"status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": [
        {"seriesID": CPI, "data": [{"year": "2026", "period": "M01", "value": "oops"}]}]}}, times=1)
    fake.add(path, json_file=fixture("v1_CUUR0000SA0.json"))
    c = get_connector("bls")
    with pytest.raises(BudgetExhausted):
        c.fetch_series(CPI)
    with pytest.raises(ConnectorError, match="not JSON"):
        c.fetch_series(CPI)
    with pytest.raises(ConnectorError, match="unreadable observation"):
        c.fetch_series(CPI)
    assert c.fetch_series(CPI).frequency == "Monthly"
    assert c.fetch_series(CPI).frequency == "Monthly"            # this good answer is a cache hit
    assert len(fake.calls) == 4 and c.client.cache_hits == 1
    with db.engine.connect() as conn:
        assert conn.execute(select(HttpCacheEntry.__table__)).all().__len__() == 1


def test_not_found_answer_stays_cached(app, db, fake):
    fake.add("/publicAPI/v1/timeseries/data/CUUR0000XXXX", json_file=fixture("error_series_does_not_exist.json"))
    c = get_connector("bls")
    for _ in range(2):
        with pytest.raises(NotFound):
            c.fetch_series("CUUR0000XXXX")
    assert len(fake.calls) == 1 and c.client.cache_hits == 1


def test_vendor_daily_threshold_is_budget_exhausted(fake, app):
    fake.add(f"/publicAPI/v1/timeseries/data/{CPI}", json_file=fixture("error_daily_threshold.json"))
    with pytest.raises(BudgetExhausted, match="BLS daily query limit reached"):
        get_connector("bls").fetch_series(CPI)


# --- through the refresh service ----------------------------------------------------------
def test_refresh_without_a_key_stores_observations(app, db, fake, this_year):
    fake.add(f"/publicAPI/v1/timeseries/data/{CPI}", json_file=fixture("v1_CUUR0000SA0.json"),
             params={"startyear": "2024", "endyear": "2026"})
    fake.add(f"/publicAPI/v1/timeseries/data/{CPI}", json_file=fixture("v1_CUUR0000SA0.json"))
    s, created, note = add_series("bls", CPI)
    assert created and note is None and s.frequency == "Monthly"   # metadata fetched with no key
    assert s.meta["source_url"] == f"https://data.bls.gov/timeseries/{CPI}"
    # A first refresh would walk all history; store one value so this one starts from 2025.
    from platform_app.core.data.observations import upsert_observations
    upsert_observations(s.id, [(date(2026, 1, 1), 325.252)])
    run = refresh_series(s, trigger="test")
    assert run.status == "ok", run.error
    assert run.since == date(2024, 12, 31) and run.rows_fetched == 19   # 2025 (11, no Oct) + 2026 (8)
    assert fake.calls[-1][2] == {"startyear": "2024", "endyear": "2026"}   # one window, 366-day lookback
    rows = db.session.execute(select(Observation).filter_by(series_id=s.id)).scalars().all()
    assert len(rows) == 19 and all(r.fetched_at is not None for r in rows)
    assert used_today("bls") == 2


def test_vendor_threshold_ends_the_run_as_budget_exhausted(app, db, fake):
    s, _, _ = add_series("bls", CPI, fetch_metadata=False)
    fake.add(f"/publicAPI/v1/timeseries/data/{CPI}", json_file=fixture("error_daily_threshold.json"))
    run = refresh_series(s, trigger="test", raise_errors=True)    # stored, never raised
    assert run.status == "budget_exhausted" and "daily query limit" in run.error


def test_local_budget_spent_sends_nothing(app, db, fake):
    app.config["CONNECTOR_DAILY_BUDGETS"] = {"bls": 0}
    s, _, _ = add_series("bls", CPI, fetch_metadata=False)
    run = refresh_series(s, trigger="test")
    assert run.status == "budget_exhausted" and fake.calls == []


def test_key_never_appears_in_archive_cache_logs_or_runs(app, db, fake, tmp_path, caplog, this_year):
    app.config.update(BLS_API_KEY=ODD_KEY, CONNECTOR_RAW_ARCHIVE=True, CONNECTOR_RAW_ARCHIVE_DIR=str(tmp_path))
    fake.add(f"/publicAPI/v2/timeseries/data/{CPI}", json_file=fixture("v2_catalog_CUUR0000SA0.json"),
             params={"catalog": "true"})
    fake.add(f"/publicAPI/v2/timeseries/data/{CPI}", status=503, body=f"busy, key {ODD_KEY}".encode(), times=1)
    echoed = {"status": "REQUEST_NOT_PROCESSED", "Results": {}, "message": [
        f"The key provided by the User is invalid: {ODD_KEY} / {urllib.parse.quote(ODD_KEY, safe='')}"]}
    fake.add(f"/publicAPI/v2/timeseries/data/{CPI}", json_body=echoed)
    with caplog.at_level(logging.DEBUG):
        s, _, _ = add_series("bls", CPI)                          # 200 with catalog: cached and archived
        from platform_app.core.data.observations import upsert_observations
        upsert_observations(s.id, [(date(2026, 1, 1), 325.252)])
        run = refresh_series(s, trigger="test")                   # 503 then a key-echoing error
    assert run.status == "error" and "rejected BLS_API_KEY" in run.error
    assert any(c[2].get("registrationkey") == ODD_KEY for c in fake.calls)   # the key really was sent
    files = glob.glob(os.path.join(str(tmp_path), "**", "*.json.gz"), recursive=True)
    archived = json.dumps([read_archived(f) for f in files], ensure_ascii=False)
    assert len(files) == 3 and "registrationkey=***" in archived
    with db.engine.connect() as conn:
        cache_rows = [dict(r._mapping) for r in conn.execute(select(HttpCacheEntry.__table__))]
    assert len(cache_rows) == 1 and "registrationkey=***" in cache_rows[0]["url"]   # the error was not kept
    assert "catalog=true" in cache_rows[0]["url"]
    cached = json.dumps(cache_rows, ensure_ascii=False,
                        default=lambda v: bytes(v).decode("utf-8", "replace") if isinstance(v, (bytes, memoryview)) else str(v))
    logged = "\n".join(f"{r.getMessage()} {json.dumps(r.__dict__, default=str, ensure_ascii=False)}"
                       for r in caplog.records)
    runs = json.dumps([r.error for r in db.session.execute(select(IngestRun)).scalars()], ensure_ascii=False)
    for form in key_forms(ODD_KEY):
        for where, text in (("archive", archived), ("cache", cached), ("logs", logged), ("runs", runs)):
            assert form not in text, (where, form)


def test_demo_fixture_lives_outside_tests_and_matches_the_test_copy():
    """The demo seed reads its own copy under platform_app, never the tests tree."""
    from platform_app.core.data import bls_demo_seed
    demo = bls_demo_seed._V1_FIXTURE
    assert demo.is_file()
    assert "tests" not in demo.relative_to(os.path.dirname(os.path.dirname(__file__))).parts
    with open(demo, "rb") as a, open(fixture("v1_CUUR0000SA0.json"), "rb") as b:
        assert a.read() == b.read()
