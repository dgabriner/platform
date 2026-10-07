"""Connector interface: a source of time series (FRED, EIA, ...).

A connector does HTTP and parsing only; it never writes to the database. The refresh service
(platform_app.core.data.refresh) stores what it returns and logs an IngestRun per attempt.

    @register
    class MyConnector(Connector):
        name = "mysource"                    # registry key, stored in series.source
        title = "My source"
        env_key = "MYSOURCE_API_KEY"         # config/env var holding the key (None: no key)
        rate_limit = RateLimit(60, 60)       # at most 60 requests per 60 s, all processes
        daily_budget = 1000                  # requests per UTC day, all processes (vendor free tier)
        cache_ttl = 600                      # reuse identical 200 responses for 10 minutes (None: off)
        auth = "query:api_key"               # how the key is sent
        license_note = "See https://example.com/terms"  # vendor terms link
        base_url = "https://api.example.com"

        def fetch_series(self, external_id) -> SeriesMeta: ...
        def fetch_observations(self, external_id, since=None) -> list[Point]: ...
"""
from dataclasses import dataclass, field
from datetime import date

from platform_app.core.connectors.ratelimit import RateLimit


class ConnectorError(Exception):
    """A fetch failed for good (bad id, bad response). Not retried by the HTTP client."""


class PermanentError(ConnectorError):
    """A failure that retrying cannot fix (refused URL or redirect, oversized or unreadable body).

    The HTTP client never retries it, and a refresh_series job that hits it ends as failed on the
    first attempt instead of going back to the queue."""

    retryable = False


class NotConfigured(ConnectorError):
    """The connector needs a key (or other setting) that is not set."""


class RetryableError(ConnectorError):
    """A temporary failure (429, 5xx, network) that is worth retrying."""

    def __init__(self, message, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class NotFound(ConnectorError):
    """The source does not know this series id."""


class BudgetExhausted(ConnectorError):
    """Today's request budget for this connector is spent (see connectors/budget.py). Not
    retried: the ingest run is stored as budget_exhausted and the job ends cleanly."""


@dataclass
class SeriesMeta:
    external_id: str
    title: str = ""
    units: str = ""
    frequency: str = ""
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Point:
    date: date
    value: float


class Connector:
    name: str = ""
    title: str = ""
    description: str = ""
    env_key: str | None = None        # config key (and env var) of the API key, if one is needed
    base_url: str = ""
    rate_limit: RateLimit | None = None
    # Requests per UTC day across every process, shared through the database. Default: the
    # vendor's free-tier daily limit (None: no daily cap). Override with CONNECTOR_DAILY_BUDGETS.
    daily_budget: int | None = None
    # Seconds an identical 200 response is reused from connector_http_cache (None or 0: never).
    # Keep it well under the shortest refresh interval, or a refresh can see an old response.
    cache_ttl: float | None = None
    # How the key is sent: "query:<param>", "header:<name>", or "none".
    auth: str = "none"
    # Short terms note with a vendor URL (required by .cursor/rules/20-connectors.mdc).
    license_note: str = ""
    # re-fetch this many days before the newest stored observation, to pick up revisions
    lookback_days: int = 0
    # Largest response body read, in bytes (None: no cap). Read in chunks by the HTTP
    # client; a bigger body raises BodyTooLarge (not retried). Default 50 MB.
    max_body_bytes: int | None = 50 * 1024 * 1024
    # Hosts a redirect may lead to. None: any host (but never https to http). See RedirectGuard.
    allowed_hosts: frozenset | None = None
    default_refresh_seconds: int = 86400

    def __init__(self, config: dict | None = None, client=None):
        from platform_app.core.connectors.http import HttpClient
        self.config = dict(config or {})
        self.client = client or HttpClient(self)

    # --- configuration ---------------------------------------------------------------
    @property
    def api_key(self) -> str | None:
        if not self.env_key:
            return None
        value = self.config.get(self.env_key)
        return value.strip() if isinstance(value, str) and value.strip() else None

    def is_configured(self) -> bool:
        return self.env_key is None or self.api_key is not None

    def not_configured_message(self) -> str:
        return f"{self.name} is not configured: set {self.env_key} in the environment (or .env)"

    @property
    def budget_limit(self) -> int | None:
        """Today's request budget: CONNECTOR_DAILY_BUDGETS[name] if set, else daily_budget."""
        overrides = self.config.get("CONNECTOR_DAILY_BUDGETS") or {}
        if isinstance(overrides, dict) and self.name in overrides:
            value = overrides[self.name]
            return None if value is None else int(value)
        return self.daily_budget

    def estimate_requests(self, with_metadata: bool) -> int:
        """Requests one refresh needs at least (checked against the budget before it starts).
        Connectors that page through results may return more."""
        return 2 if with_metadata else 1

    def require_configured(self):
        if not self.is_configured():
            raise NotConfigured(self.not_configured_message())

    def status(self) -> dict:
        """Safe to show anywhere: never includes the key itself."""
        return {"name": self.name, "title": self.title or self.name, "description": self.description,
                "env_key": self.env_key, "configured": self.is_configured(),
                "message": "ready" if self.is_configured() else self.not_configured_message(),
                "rate_limit": str(self.rate_limit) if self.rate_limit else None,
                "daily_budget": self.budget_limit,
                "cache_ttl": self.cache_ttl or None, "auth": self.auth,
                "license_note": self.license_note, "base_url": self.base_url}

    def redact(self, text: str) -> str:
        """Hide the API key in a URL, log line or error: the raw key and its URL-encoded forms
        (urllib.parse.quote with and without "/" safe, and quote_plus), which is how it appears
        in a query string built by urlencode."""
        key = self.api_key
        if not key or not text:
            return text
        from urllib.parse import quote, quote_plus
        forms = {key, quote(key), quote(key, safe=""), quote_plus(key), quote_plus(key, safe="/")}
        for form in sorted(forms, key=len, reverse=True):  # longest first, so no partial leftovers
            text = text.replace(form, "***")
        return text

    # --- the interface ---------------------------------------------------------------
    def fetch_series(self, external_id: str) -> SeriesMeta:
        raise NotImplementedError

    def fetch_observations(self, external_id: str, since: date | None = None) -> list[Point]:
        """Observations dated `since` or later (all history when None), oldest first."""
        raise NotImplementedError
