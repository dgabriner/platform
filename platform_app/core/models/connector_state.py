"""Connector state shared by every process: the short-window rate limit per connector
(`connector_rate_limits`) and the HTTP response cache (`connector_http_cache`). The daily
request count lives in `connector_budgets` (connector_budget.py). See
platform_app/core/connectors/ratelimit.py, cache.py and docs/data.md."""
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow


class ConnectorRateLimit(db.Model):
    """Sliding window of recent request times for one connector, shared by all workers.

    `calls` holds the wall-clock times (Unix seconds) of the requests made in the current
    window, oldest first; it never holds more than the connector's max_calls entries. It does
    not count requests over time: that is connector_budgets."""
    __tablename__ = "connector_rate_limits"

    connector = db.Column(db.String(40), primary_key=True)
    calls = db.Column(db.JSON, nullable=False, default=list)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __repr__(self):
        return f"<ConnectorRateLimit {self.connector} {len(self.calls or [])} in window>"


class HttpCacheEntry(db.Model):
    """One cached 200 response of a connector request, valid until `expires_at` (from the
    connector's `cache_ttl`). `cache_key` is a SHA-256 of connector, method, URL and sorted
    query (key included, so different keys never share entries). `url`, `headers` and `body` are
    stored redacted, and an entry still holding the key is never written (P2.8). `fetched_at` is
    when the source answered; a hit hands it on, so provenance stays true."""
    __tablename__ = "connector_http_cache"

    id = db.Column(db.Integer, primary_key=True)
    connector = db.Column(db.String(40), nullable=False, index=True)
    cache_key = db.Column(db.String(64), nullable=False, unique=True)
    url = db.Column(db.Text, nullable=False, default="")
    status = db.Column(db.Integer, nullable=False, default=200)
    headers = db.Column(db.JSON, nullable=False, default=dict)
    body = db.Column(db.LargeBinary, nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False, default=0)
    fetched_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)

    def __repr__(self):
        return f"<HttpCacheEntry {self.connector} {self.size_bytes}B until {self.expires_at}>"
