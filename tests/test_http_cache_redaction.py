"""P2.8: the HTTP response cache never stores the API key (URL, headers and body are redacted
before put, and an entry that still holds the key in any form is not cached), and a cache hit
carries the entry's own fetched_at through to the observations it feeds. Offline."""
import json
import urllib.parse
from datetime import timedelta

import pytest
from sqlalchemy import select

from platform_app.core.connectors import CONNECTORS, Connector, register
from platform_app.core.connectors.cache import key_forms
from platform_app.core.connectors.http import HttpClient
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.models import HttpCacheEntry, Observation
from platform_app.core.utils import utcnow

# "/", "+", "&", "=", space, "%", "?", "#", "@" and a non-ASCII letter: raw, quote() and
# quote_plus() forms all differ from each other
KEY = "s3cr/et+k&y=1 50%?#@\u00e9"
URL = "https://example.invalid/echo"


class Echo(Connector):
    name = "echo_test"
    env_key = "ECHO_TEST_KEY"
    base_url = "https://example.invalid"
    cache_ttl = 60


class NoRedact(Echo):
    """A connector whose redact() forgets to hide the key: the cache must refuse its entries."""
    name = "noredact_test"

    def redact(self, text):
        return text


def _forms(key):
    q = urllib.parse
    return {key, q.quote(key), q.quote(key, safe=""), q.quote_plus(key), q.quote_plus(key, safe="/")}


def _echo_body(key):
    """A vendor echoing the request back: the key in raw, quote() and quote_plus() forms."""
    q = urllib.parse
    return json.dumps({"request": f"{URL}?api_key={q.quote_plus(key)}", "path_form": q.quote(key),
                       "plain": key, "data": [1, 2]}, ensure_ascii=False).encode()


@pytest.fixture()
def echo(app):
    register(Echo)
    register(NoRedact)
    t = FakeTransport().add("/echo", body=_echo_body(KEY),
                            headers={"content-type": "application/json", "x-echo-key": KEY,
                                     "link": f"<{URL}?api_key={urllib.parse.quote(KEY, safe='')}>"})
    app.extensions["connector_transport"] = t
    app.extensions["connector_sleep"] = t.sleep
    yield t
    CONNECTORS.pop("echo_test", None)
    CONNECTORS.pop("noredact_test", None)


def _raw_rows(db):
    """Every column of every cache row, as stored (bytes kept as bytes)."""
    with db.engine.connect() as conn:
        return [dict(r._mapping) for r in conn.execute(select(HttpCacheEntry.__table__))]


def _row_blob(row) -> bytes:
    parts = []
    for v in row.values():
        if isinstance(v, (bytes, bytearray, memoryview)):
            parts.append(bytes(v))
        else:
            parts.append(json.dumps(v, default=str, ensure_ascii=False).encode())
            parts.append(json.dumps(v, default=str).encode())
    return b"\n".join(parts)


def test_key_with_special_characters_appears_nowhere_in_the_cache(db, echo):
    c = HttpClient(Echo({"ECHO_TEST_KEY": KEY}))
    resp = c.get(URL, {"api_key": KEY, "q": "1"})
    assert resp.status == 200 and KEY.encode() in resp.body     # the caller still gets the real answer
    rows = _raw_rows(db)
    assert len(rows) == 1
    blob = _row_blob(rows[0])
    for form in _forms(KEY) | key_forms(KEY):
        assert form.encode() not in blob, form
    row = rows[0]
    assert "api_key=***" in row["url"] and row["headers"]["x-echo-key"] == "***"
    assert json.loads(bytes(row["body"]))["plain"] == "***" and row["size_bytes"] == len(bytes(row["body"]))
    # the next identical request is a hit, and what it returns is the redacted entry
    hit = HttpClient(Echo({"ECHO_TEST_KEY": KEY})).get(URL, {"q": "1", "api_key": KEY})
    assert len(echo.calls) == 1 and KEY.encode() not in hit.body and json.loads(hit.body)["data"] == [1, 2]


def test_entry_that_still_holds_the_key_is_not_cached(db, echo, caplog):
    c = HttpClient(NoRedact({"ECHO_TEST_KEY": KEY}))
    assert c.get(URL, {"api_key": KEY}).status == 200
    assert _raw_rows(db) == [] and "still contains the API key" in caplog.text
    c.get(URL, {"api_key": KEY})                               # so the next request asks the source
    assert len(echo.calls) == 2 and c.cache_hits == 0


@pytest.mark.parametrize("where", ["body", "header"])
def test_json_escaped_key_left_by_redact_is_refused(app, db, where):
    """redact() replaces raw and URL-encoded forms; a JSON-escaped form (a key with a quote or
    backslash) survives it, so the guard refuses the entry instead."""
    key = 'k"ey\\with-quote'
    register(Echo)
    t = FakeTransport().add("/echo", body=json.dumps({"echo": key}).encode() if where == "body" else b"{}",
                            headers={"x-echo": json.dumps(key)} if where == "header" else {})
    app.extensions["connector_transport"] = t
    try:
        HttpClient(Echo({"ECHO_TEST_KEY": key})).get(URL)
        assert _raw_rows(db) == []
    finally:
        CONNECTORS.pop("echo_test", None)


def test_binary_body_survives_redaction_byte_for_byte(app, db):
    register(Echo)
    body = bytes(range(256)) + KEY.encode()
    t = FakeTransport().add("/echo", body=body)
    app.extensions["connector_transport"] = t
    try:
        HttpClient(Echo({"ECHO_TEST_KEY": KEY})).get(URL)
        (row,) = _raw_rows(db)
        assert bytes(row["body"]) == bytes(range(256)) + b"***"
    finally:
        CONNECTORS.pop("echo_test", None)


def test_cache_hit_carries_the_entry_fetched_at(db, echo):
    c = HttpClient(Echo({"ECHO_TEST_KEY": KEY}))
    first = c.get(URL, {"q": "1"})
    assert first.fetched_at is not None and c.fetched_times == [first.fetched_at]
    old = (utcnow() - timedelta(seconds=40)).replace(microsecond=0)
    db.session.execute(db.update(HttpCacheEntry).values(fetched_at=old))
    db.session.commit()
    b = HttpClient(Echo({"ECHO_TEST_KEY": KEY}))
    hit = b.get(URL, {"q": "1"})
    assert b.cache_hits == 1 and hit.fetched_at == old and b.fetched_times == [old]
    assert b.oldest_fetched_since(0) == old and b.oldest_fetched_since(1) is None


def test_refresh_from_cache_stamps_observations_with_the_entry_fetched_at(app, db):
    from platform_app.core.data.refresh import add_series, refresh_series
    from tests.data_helpers import offline_fred
    fake = offline_fred(app)
    s, _, _ = add_series("fred", "DGS10")
    run = refresh_series(s)                                    # network: cached at time T
    assert run.status == "ok" and run.http_requests == 1
    old = (utcnow() - timedelta(minutes=5)).replace(microsecond=0)   # within FRED's 600 s TTL
    db.session.execute(db.update(HttpCacheEntry).values(fetched_at=old))
    db.session.execute(db.delete(Observation).where(Observation.series_id == s.id))
    db.session.commit()
    n_calls = len(fake.calls)
    run2 = refresh_series(s)                                   # same request again: a cache hit
    assert run2.status == "ok" and run2.http_requests == 0 and len(fake.calls) == n_calls
    db.session.expire_all()
    stamps = {o.fetched_at for o in db.session.execute(
        db.select(Observation).filter_by(series_id=s.id)).scalars()}
    assert stamps == {old}                                     # not "now": the source answered at `old`
    assert s.last_fetched == old
