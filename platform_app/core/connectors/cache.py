"""HTTP response cache for connectors, shared by every process (table connector_http_cache).

A connector opts in with `cache_ttl = <seconds>`; None or 0 (the default) means no caching.
Only 200 responses are stored, at most CONNECTOR_HTTP_CACHE_MAX_BYTES each. A hit returns the
stored response without touching the network, the daily budget (budget.py) or the
short-window rate limit, and it is not written to the raw archive. The cache is best-effort:
a database error is logged and the request simply goes to the network.

Nothing secret is stored: before a write, the URL, every header name and value and the body
go through the connector's redact() (P2.8), and an entry that still contains the API key in
any form (raw, quote(), quote_plus(), JSON-escaped) is not cached at all. A hit carries the
entry's own fetched_at, so observations it feeds are stamped with when the source answered.

Like the shared rate limiter, every read and write uses its own short connection, never the
caller's session. Set CONNECTOR_HTTP_CACHE=false to turn it off everywhere.
"""
import hashlib
import json
import logging
import urllib.parse
from datetime import timedelta

from platform_app.core.numbers import parse_finite, parse_int
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.connectors")


def cache_key(connector_name: str, method: str, url: str, params: dict | None) -> str:
    """Same request, same key, whatever the order of `params`. The API key is part of the
    hashed text (two keys never share entries) but is never stored."""
    query = urllib.parse.urlencode(sorted((str(k), str(v)) for k, v in (params or {}).items()))
    return hashlib.sha256(f"{connector_name}\n{method.upper()}\n{url}\n{query}".encode()).hexdigest()


def key_forms(key: str | None) -> set[str]:
    """Every form the API key can take in a URL, header or body: raw, quote() (with and
    without "/" safe), quote_plus(), and the JSON-escaped forms of each."""
    if not key:
        return set()
    forms = {key, urllib.parse.quote(key), urllib.parse.quote(key, safe=""), urllib.parse.quote_plus(key),
             urllib.parse.quote_plus(key, safe="/")}
    forms |= {json.dumps(f)[1:-1] for f in forms} | {json.dumps(f, ensure_ascii=False)[1:-1] for f in forms}
    return {f for f in forms if f}


def _redact_bytes(redact, body: bytes) -> bytes:
    # surrogateescape round-trips any byte string exactly, so a binary body is never mangled
    return redact(body.decode("utf-8", "surrogateescape")).encode("utf-8", "surrogateescape")


def redacted_entry(connector, url: str, headers: dict, body: bytes):
    """(url, headers, body) passed through connector.redact(), or None when the key still shows
    up anywhere afterwards (then the response must not be cached)."""
    redact = connector.redact if connector is not None else (lambda text: text)
    safe_url = redact(url)
    safe_headers = {redact(str(k)): redact(str(v)) for k, v in (headers or {}).items()}
    safe_body = _redact_bytes(redact, body)
    forms = key_forms(getattr(connector, "api_key", None))
    if forms:
        # header names and values as they are and as the JSON column stores them
        text = "\n".join([safe_url, *safe_headers, *safe_headers.values(), json.dumps(safe_headers),
                          json.dumps(safe_headers, ensure_ascii=False)])
        if any(f in text or f.encode("utf-8", "surrogateescape") in safe_body for f in forms):
            return None
    return safe_url, safe_headers, safe_body


class HttpCache:
    def __init__(self, engine, connector_name: str, ttl_seconds: float, max_bytes: int, connector=None):
        self.engine = engine
        self.connector = connector_name
        self.ttl = parse_finite(ttl_seconds, field="cache_ttl", min=0, max=86400 * 366)
        self.max_bytes = parse_int(max_bytes, field="cache_max_bytes", min=1, max=500_000_000)
        self.source = connector   # the Connector: its redact() and api_key guard every write

    @classmethod
    def for_connector(cls, connector):
        """The cache to use for `connector`, or None (no cache_ttl, cache off, no app context)."""
        from flask import current_app, has_app_context
        ttl = getattr(connector, "cache_ttl", None)
        if not ttl or ttl <= 0 or not has_app_context() or not current_app.config.get("CONNECTOR_HTTP_CACHE", True):
            return None
        from platform_app.core.extensions import db
        return cls(db.engine, connector.name, ttl, current_app.config.get("CONNECTOR_HTTP_CACHE_MAX_BYTES", 5_000_000),
                   connector=connector)

    def get(self, key: str):
        from sqlalchemy import select
        from sqlalchemy.exc import SQLAlchemyError

        from platform_app.core.connectors.http import Response
        from platform_app.core.models import HttpCacheEntry
        t = HttpCacheEntry.__table__
        try:
            with self.engine.connect() as conn:
                row = conn.execute(select(t.c.status, t.c.body, t.c.headers, t.c.fetched_at)
                                   .where(t.c.cache_key == key, t.c.expires_at > utcnow())).first()
        except SQLAlchemyError as exc:
            log.warning("http cache read failed; using the network",
                        extra={"connector": self.connector, "error": str(exc).splitlines()[0]})
            return None
        if row is None:
            return None
        return Response(row.status, bytes(row.body), dict(row.headers or {}), fetched_at=row.fetched_at)

    def delete(self, key: str) -> bool:
        """Drop one entry (True if a row went). For a connector whose vendor answers errors with
        HTTP 200 (BLS): the response is cached before the connector reads it, so the connector
        discards it once it sees the error, and the next request asks the source again."""
        from sqlalchemy import delete
        from sqlalchemy.exc import SQLAlchemyError

        from platform_app.core.models import HttpCacheEntry
        t = HttpCacheEntry.__table__
        try:
            with self.engine.begin() as conn:
                return bool(conn.execute(delete(t).where(t.c.cache_key == key)).rowcount)
        except SQLAlchemyError as exc:
            log.warning("http cache delete failed", extra={"connector": self.connector,
                                                           "error": str(exc).splitlines()[0]})
            return False

    def put(self, key: str, safe_url: str, resp) -> bool:
        """Store a 200 response (True), or skip it (False: other status, too big, the API key
        still in it after redact(), or a DB error). URL, headers and body are redacted first."""
        if resp.status != 200 or len(resp.body) > self.max_bytes:
            return False
        entry = redacted_entry(self.source, safe_url, resp.headers, resp.body)
        if entry is None:
            log.warning("http cache write skipped: response still contains the API key after redact()",
                        extra={"connector": self.connector})
            return False
        safe_url, safe_headers, safe_body = entry
        from sqlalchemy import delete
        from sqlalchemy.dialects import postgresql, sqlite
        from sqlalchemy.exc import SQLAlchemyError

        from platform_app.core.models import HttpCacheEntry
        t = HttpCacheEntry.__table__
        now = utcnow()
        fetched_at = getattr(resp, "fetched_at", None) or now
        values = dict(connector=self.connector, cache_key=key, url=safe_url, status=resp.status,
                      headers=safe_headers, body=safe_body, size_bytes=len(safe_body),
                      fetched_at=fetched_at, expires_at=fetched_at + timedelta(seconds=self.ttl))
        try:
            with self.engine.begin() as conn:
                insert = postgresql.insert if conn.dialect.name == "postgresql" else sqlite.insert
                stmt = insert(t).values(**values)
                conn.execute(stmt.on_conflict_do_update(
                    index_elements=[t.c.cache_key],
                    set_={k: stmt.excluded[k] for k in values if k != "cache_key"}))
                conn.execute(delete(t).where(t.c.connector == self.connector, t.c.expires_at <= now))
        except SQLAlchemyError as exc:
            log.warning("http cache write failed", extra={"connector": self.connector,
                                                          "error": str(exc).splitlines()[0]})
            return False
        return True
