"""Connector HTTP response cache: TTL from the connector's cache_ttl, a hit skips the network
(proved with FakeTransport call counts). Offline."""
import os

import pytest

from platform_app.core.connectors import CONNECTORS, Connector, RateLimit, register
from platform_app.core.connectors.budget import used_today
from platform_app.core.connectors.cache import cache_key
from platform_app.core.connectors.http import HttpClient
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.models import ConnectorRateLimit, HttpCacheEntry
from tests.data_helpers import FRED_KEY, offline_fred

TIINGO_FIX = os.path.join(os.path.dirname(__file__), "fixtures", "tiingo")
TIINGO_KEY = "fake-tiingo-token"
# HTTP cache TTL per core connector: short, so a scheduled refresh never reads an old response
CORE_CACHE_TTLS = {"fred": 600, "eia": 600, "usda": 3600, "tiingo": 900, "bls": 3600, "pinksheet": 3600}


class Cached(Connector):
    name = "cached_test"
    env_key = "CACHED_TEST_KEY"
    base_url = "https://example.invalid"
    rate_limit = RateLimit(50, 60)
    daily_budget = 100
    cache_ttl = 60


class Uncached(Connector):
    name = "uncached_test"
    base_url = "https://example.invalid"


@pytest.fixture()
def fake(app):
    register(Cached)
    register(Uncached)
    t = FakeTransport().add("/x", json_body={"n": 1}).add("/missing", status=404, json_body={"error": "no"})
    app.extensions["connector_transport"] = t
    app.extensions["connector_sleep"] = t.sleep
    yield t
    CONNECTORS.pop("cached_test", None)
    CONNECTORS.pop("uncached_test", None)


def _entries(db):
    db.session.expire_all()
    return db.session.execute(db.select(HttpCacheEntry)).scalars().all()


def test_cached_hit_skips_network_and_rate_budget(db, fake):
    a = HttpClient(Cached({"CACHED_TEST_KEY": "sekrit-key"}))
    assert a.get_json("https://example.invalid/x", {"q": "1", "api_key": "sekrit-key"}) == (200, {"n": 1})
    assert len(fake.calls) == 1 and a.requests == 1 and a.cache_hits == 0
    # another client (another process in effect), same request with params in another order
    b = HttpClient(Cached({"CACHED_TEST_KEY": "sekrit-key"}))
    assert b.get_json("https://example.invalid/x", {"api_key": "sekrit-key", "q": "1"}) == (200, {"n": 1})
    assert len(fake.calls) == 1 and b.requests == 0 and b.cache_hits == 1
    # a hit costs no daily budget and no rate-limit slot
    assert used_today("cached_test") == 1
    assert len(db.session.get(ConnectorRateLimit, "cached_test").calls) == 1
    (entry,) = _entries(db)
    assert entry.connector == "cached_test" and entry.size_bytes == len(b'{"n": 1}')
    assert "sekrit-key" not in entry.url and "api_key=***" in entry.url   # stored redacted
    ttl = (entry.expires_at - entry.fetched_at).total_seconds()
    assert ttl == pytest.approx(Cached.cache_ttl)                          # TTL from cache_ttl


def test_different_request_or_key_is_a_miss(db, fake):
    c = HttpClient(Cached({}))
    c.get("https://example.invalid/x", {"q": "1"})
    c.get("https://example.invalid/x", {"q": "2"})
    c.get("https://example.invalid/x", {"q": "1", "api_key": "other"})
    assert len(fake.calls) == 3 and len(_entries(db)) == 3
    assert cache_key("cached_test", "GET", "u", {"a": 1, "b": 2}) == cache_key("cached_test", "get", "u", {"b": 2, "a": 1})


def test_discard_cached_drops_only_that_entry(db, fake):
    """For vendors that send errors as HTTP 200 (BLS): the connector forgets the bad answer."""
    c = HttpClient(Cached({}))
    c.get("https://example.invalid/x", {"q": "1"})
    c.get("https://example.invalid/x", {"q": "2"})
    assert c.discard_cached("https://example.invalid/x", {"q": "1"}) is True
    assert c.discard_cached("https://example.invalid/x", {"q": "1"}) is False      # already gone
    assert len(_entries(db)) == 1
    c.get("https://example.invalid/x", {"q": "1"})                                # asks the source again
    c.get("https://example.invalid/x", {"q": "2"})                                # still a hit
    assert len(fake.calls) == 3 and c.cache_hits == 1
    assert HttpClient(Uncached({})).discard_cached("https://example.invalid/x") is False   # no cache: no-op


def test_expired_entry_goes_back_to_the_network(db, fake):
    from platform_app.core.utils import utcnow
    c = HttpClient(Cached({}))
    c.get("https://example.invalid/x")
    db.session.execute(db.update(HttpCacheEntry).values(expires_at=utcnow()))
    db.session.commit()
    c.get("https://example.invalid/x")
    assert len(fake.calls) == 2 and c.cache_hits == 0
    (entry,) = _entries(db)   # refreshed in place, expired rows pruned
    assert entry.expires_at > utcnow()


def test_only_200_is_cached_and_no_ttl_means_no_cache(db, fake):
    c = HttpClient(Cached({}))
    assert c.get("https://example.invalid/missing").status == 404
    assert c.get("https://example.invalid/missing").status == 404
    assert len(fake.calls) == 2 and _entries(db) == []
    u = HttpClient(Uncached({}))
    u.get("https://example.invalid/x")
    u.get("https://example.invalid/x")
    assert len(fake.calls) == 4 and _entries(db) == []


def test_bypass_and_switch_off(app, db, fake):
    c = HttpClient(Cached({}))
    c.get("https://example.invalid/x")
    c.bypass_cache = True
    c.get("https://example.invalid/x")
    assert len(fake.calls) == 2 and c.cache_hits == 0
    app.config["CONNECTOR_HTTP_CACHE"] = False
    db.session.execute(db.delete(HttpCacheEntry))
    db.session.commit()
    HttpClient(Cached({})).get("https://example.invalid/x")
    assert len(fake.calls) == 3 and _entries(db) == []
    app.config["CONNECTOR_HTTP_CACHE"] = True
    app.config["CONNECTOR_HTTP_CACHE_MAX_BYTES"] = 3     # bigger than this is not stored
    HttpClient(Cached({})).get("https://example.invalid/x")
    assert _entries(db) == []


def test_cache_failure_falls_back_to_network(db, fake, caplog):
    HttpCacheEntry.__table__.drop(db.engine)
    try:
        c = HttpClient(Cached({}))
        assert c.get_json("https://example.invalid/x") == (200, {"n": 1})
        assert len(fake.calls) == 1 and "http cache read failed" in caplog.text
    finally:
        HttpCacheEntry.__table__.create(db.engine)


def test_fred_metadata_is_reused_and_full_refresh_bypasses(app, db):
    from platform_app.core.connectors import get_connector
    from platform_app.core.data.refresh import add_series, refresh_series
    fake = offline_fred(app)
    assert get_connector("fred").cache_ttl == 600
    get_connector("fred").fetch_series("DGS10")
    s, _, _ = add_series("fred", "DGS10")          # metadata again: served from the cache
    assert [c[0:2] for c in fake.calls] == [("GET", "https://api.stlouisfed.org/fred/series")]
    run = refresh_series(s, full=True)              # full refresh asks the source again
    assert run.status == "ok" and run.http_requests == 2 and len(fake.calls) == 3
    assert all(FRED_KEY not in e.url for e in _entries(db))


def test_core_connectors_declare_a_short_cache_ttl(app):
    from platform_app.core.connectors import get_connector
    for name, ttl in CORE_CACHE_TTLS.items():
        c = get_connector(name)
        assert c.cache_ttl == ttl and c.status()["cache_ttl"] == ttl, name
        assert 0 < c.cache_ttl <= 3600 and c.cache_ttl < c.default_refresh_seconds, name
    assert Connector.cache_ttl is None            # opt-in: a new connector caches nothing by default


def test_tiingo_uses_the_shared_cache_and_rate_limit_like_fred(app, db):
    """A P2.3 connector gets the cache and the shared budget through self.client, no own code."""
    from platform_app.core.connectors import get_connector
    from platform_app.core.data.refresh import add_series
    app.config["TIINGO_API_KEY"] = TIINGO_KEY
    fake = FakeTransport().add("/tiingo/daily/AAPL", json_file=os.path.join(TIINGO_FIX, "meta_AAPL.json"))
    app.extensions["connector_transport"] = fake
    app.extensions["connector_sleep"] = fake.sleep
    get_connector("tiingo").fetch_series("AAPL")    # network, stored in the cache
    s, created, _ = add_series("tiingo", "AAPL")    # a new connector instance: answered by the cache
    assert created and s.title == "Apple Inc"
    assert [c[1] for c in fake.calls] == ["https://api.tiingo.com/tiingo/daily/AAPL"]
    assert used_today("tiingo") == 1                                       # one budget unit spent
    assert len(db.session.get(ConnectorRateLimit, "tiingo").calls) == 1    # and one window slot
    (entry,) = _entries(db)
    assert entry.connector == "tiingo" and TIINGO_KEY not in entry.url and "token=***" in entry.url
    assert (entry.expires_at - entry.fetched_at).total_seconds() == pytest.approx(900)


def test_cache_hit_is_not_archived_and_budget_is_checked_only_on_misses(app, db, fake, tmp_path):
    """Main's file raw archive keeps real responses only; a spent daily budget still serves hits."""
    from platform_app.core.connectors import BudgetExhausted
    app.config.update(CONNECTOR_RAW_ARCHIVE=True, CONNECTOR_RAW_ARCHIVE_DIR=str(tmp_path / "raw"))
    a = HttpClient(Cached({}))
    a.get("https://example.invalid/x")
    b = HttpClient(Cached({}))
    b.get("https://example.invalid/x")
    assert len(a.archived) == 1 and b.archived == [] and b.cache_hits == 1
    app.config["CONNECTOR_DAILY_BUDGETS"] = {"cached_test": 1}   # spent by a's request
    c = HttpClient(Cached(dict(app.config)))
    assert c.get("https://example.invalid/x").status == 200      # a hit needs no budget
    with pytest.raises(BudgetExhausted):
        c.get("https://example.invalid/x", {"q": "new"})         # a miss does
    assert len(fake.calls) == 1
