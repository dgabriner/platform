"""HTTP response cache for connectors, shared by every process (table connector_http_cache).

A connector opts in with `cache_ttl = <seconds>`; None or 0 (the default) means no caching.
Only 200 responses are stored, at most CONNECTOR_HTTP_CACHE_MAX_BYTES each. A hit returns the
stored response without touching the network, the daily budget (budget.py) or the
short-window rate limit, and it is not written to the raw archive. The cache is best-effort:
a database error is logged and the request simply goes to the network.

Like the shared rate limiter, every read and write uses its own short connection, never the
caller's session. Set CONNECTOR_HTTP_CACHE=false to turn it off everywhere.
"""
import hashlib
import logging
import urllib.parse
from datetime import timedelta

from platform_app.core.utils import utcnow

log = logging.getLogger("platform.connectors")


def cache_key(connector_name: str, method: str, url: str, params: dict | None) -> str:
    """Same request, same key, whatever the order of `params`. The API key is part of the
    hashed text (two keys never share entries) but is never stored."""
    query = urllib.parse.urlencode(sorted((str(k), str(v)) for k, v in (params or {}).items()))
    return hashlib.sha256(f"{connector_name}\n{method.upper()}\n{url}\n{query}".encode()).hexdigest()


class HttpCache:
    def __init__(self, engine, connector_name: str, ttl_seconds: float, max_bytes: int):
        self.engine = engine
        self.connector = connector_name
        self.ttl = float(ttl_seconds)
        self.max_bytes = int(max_bytes)

    @classmethod
    def for_connector(cls, connector):
        """The cache to use for `connector`, or None (no cache_ttl, cache off, no app context)."""
        from flask import current_app, has_app_context
        ttl = getattr(connector, "cache_ttl", None)
        if not ttl or ttl <= 0 or not has_app_context() or not current_app.config.get("CONNECTOR_HTTP_CACHE", True):
            return None
        from platform_app.core.extensions import db
        return cls(db.engine, connector.name, ttl, current_app.config.get("CONNECTOR_HTTP_CACHE_MAX_BYTES", 5_000_000))

    def get(self, key: str):
        from sqlalchemy import select
        from sqlalchemy.exc import SQLAlchemyError

        from platform_app.core.connectors.http import Response
        from platform_app.core.models import HttpCacheEntry
        t = HttpCacheEntry.__table__
        try:
            with self.engine.connect() as conn:
                row = conn.execute(select(t.c.status, t.c.body, t.c.headers)
                                   .where(t.c.cache_key == key, t.c.expires_at > utcnow())).first()
        except SQLAlchemyError as exc:
            log.warning("http cache read failed; using the network",
                        extra={"connector": self.connector, "error": str(exc).splitlines()[0]})
            return None
        if row is None:
            return None
        return Response(row.status, bytes(row.body), dict(row.headers or {}))

    def put(self, key: str, safe_url: str, resp) -> bool:
        """Store a 200 response (True), or skip it (False: other status, too big, or a DB error)."""
        if resp.status != 200 or len(resp.body) > self.max_bytes:
            return False
        from sqlalchemy import delete
        from sqlalchemy.dialects import postgresql, sqlite
        from sqlalchemy.exc import SQLAlchemyError

        from platform_app.core.models import HttpCacheEntry
        t = HttpCacheEntry.__table__
        now = utcnow()
        values = dict(connector=self.connector, cache_key=key, url=safe_url, status=resp.status,
                      headers=dict(resp.headers or {}), body=resp.body, size_bytes=len(resp.body),
                      fetched_at=now, expires_at=now + timedelta(seconds=self.ttl))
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
