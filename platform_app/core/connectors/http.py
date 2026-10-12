"""HTTP for connectors: stdlib urllib (no extra dependency), a pluggable transport so tests
replay recorded responses, the shared HTTP response cache (connectors/cache.py, checked first:
a hit costs nothing below), the shared daily request budget (connectors/budget.py), the shared
short-window rate limit (connectors/ratelimit.py), the raw archive, and retries with
exponential backoff on 429, 5xx and network errors (honouring Retry-After).

Network stays off unless CONNECTOR_ALLOW_NETWORK is true. BaseConfig defaults that
flag to false, and a missing config value is treated as false. TestingConfig forces
false too: the default transport refuses to connect, so a test that forgot its fake
transport fails instead of calling an API.
Tests set `app.extensions["connector_transport"] = FakeTransport(...)` (and
`app.extensions["connector_sleep"]` to skip real backoff waits).
"""
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime

from platform_app.core.connectors.archive import archive_response
from platform_app.core.connectors.base import ConnectorError, PermanentError, RetryableError
from platform_app.core.connectors.cache import HttpCache, cache_key
from platform_app.core.connectors.ratelimit import shared_limiter_for
from platform_app.core.numbers import NotFiniteError, parse_finite, parse_int
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.connectors")
RETRY_STATUSES = {429, 500, 502, 503, 504}


@dataclass
class Response:
    status: int
    body: bytes = b""
    headers: dict = field(default_factory=dict)
    # UTC time the source sent this response: set by HttpClient on a network answer, and taken
    # from the cache entry on a hit (so a hit never claims to be fresher than it is).
    fetched_at: datetime | None = None

    def json(self):
        return json.loads(self.body.decode("utf-8") or "null")


class NetworkDisabled(ConnectorError):
    pass


DEFAULT_MAX_BODY_BYTES = 50 * 1024 * 1024   # per response; a connector can set max_body_bytes
_READ_CHUNK = 64 * 1024


class BodyTooLarge(PermanentError):
    """The response body passed the byte cap. Permanent (not RetryableError): never retried."""


def _read_capped(stream, max_bytes: int | None, url: str) -> bytes:
    """Read a response in chunks and stop as soon as it passes max_bytes (None: no cap), so a
    huge download never sits in memory whole. A Content-Length over the cap fails before any
    body is read."""
    if max_bytes is None:
        return stream.read()
    headers = getattr(stream, "headers", None)
    length = headers.get("Content-Length") if headers is not None else None
    if length and str(length).isdigit() and int(length) > max_bytes:
        raise BodyTooLarge(f"response body {length} bytes is over the {max_bytes} byte cap: {url}")
    parts, total = [], 0
    while True:
        chunk = stream.read(_READ_CHUNK)
        if not chunk:
            return b"".join(parts)
        total += len(chunk)
        if total > max_bytes:
            raise BodyTooLarge(f"response body is over the {max_bytes} byte cap: {url}")
        parts.append(chunk)


class RedirectRefused(PermanentError):
    """A redirect that would downgrade https to http, or leave the connector's host allowlist."""


class RedirectGuard(urllib.request.HTTPRedirectHandler):
    """Follows redirects like urllib does, except: an https to http downgrade is always refused,
    and when `allowed_hosts` is set (Pink Sheet) a redirect to any other host is refused too."""

    def __init__(self, allowed_hosts=None):
        super().__init__()
        self.allowed_hosts = frozenset(h.lower() for h in allowed_hosts) if allowed_hosts else None

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old = urllib.parse.urlsplit(req.full_url)
        new = urllib.parse.urlsplit(newurl)
        reason = None
        if old.scheme == "https" and new.scheme != "https":
            reason = "downgrades https to " + (new.scheme or "a relative scheme")
        elif self.allowed_hosts is not None and (new.hostname or "").lower() not in self.allowed_hosts:
            reason = f"leaves the allowed hosts ({', '.join(sorted(self.allowed_hosts))})"
        if reason:
            if fp is not None:
                fp.close()
            raise RedirectRefused(f"refused HTTP {code} redirect from {req.full_url.split('?')[0]} to "
                                  f"{newurl.split('?')[0]}: it {reason}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class UrllibTransport:
    """The real network transport. Redirects go through RedirectGuard (see its docstring)."""

    def __init__(self, allow_network: bool = False, max_bytes: int | None = DEFAULT_MAX_BODY_BYTES,
                 allowed_hosts=None):
        self.allow_network = allow_network
        self.max_bytes = max_bytes
        self.allowed_hosts = allowed_hosts

    def __call__(self, method: str, url: str, headers: dict, timeout: float) -> Response:
        if not self.allow_network:
            raise NetworkDisabled(f"Network access is disabled here (CONNECTOR_ALLOW_NETWORK=false): {method} "
                                  f"{url.split('?')[0]}")
        req = urllib.request.Request(url, method=method, headers=headers)
        safe_url = url.split("?")[0]
        try:
            opener = urllib.request.build_opener(RedirectGuard(self.allowed_hosts))
            with opener.open(req, timeout=timeout) as resp:  # noqa: S310 (https URLs only)
                body = _read_capped(resp, self.max_bytes, safe_url)
                return Response(resp.status, body, {k.lower(): v for k, v in resp.headers.items()})
        except urllib.error.HTTPError as exc:
            body = _read_capped(exc, self.max_bytes, safe_url) or b""
            return Response(exc.code, body, {k.lower(): v for k, v in (exc.headers or {}).items()})
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RetryableError(f"network error: {getattr(exc, 'reason', exc)}") from None


def _retry_after(ra):
    """Seconds from a Retry-After header, or None when it is missing or not a finite whole number.

    ``nan``, ``inf`` and ``1e400`` are not digit strings, so they are ignored and the client
    uses its own backoff instead of sleeping a non-finite delay.
    """
    if ra is None:
        return None
    text = str(ra).strip()
    if not text.isdigit():
        return None
    try:
        return parse_finite(text, field="retry_after", min=0, max=86400)
    except NotFiniteError:
        return None


def _spend_budget(connector) -> None:
    """Claim one request from the connector's daily budget (raises BudgetExhausted). Needs the
    database, so outside an app context (plain unit use) there is nothing to count against."""
    from flask import has_app_context
    limit = connector.budget_limit
    if limit is None or not has_app_context():
        return
    from platform_app.core.connectors.budget import consume
    consume(connector.name, limit)


def _app_settings():
    from flask import current_app, has_app_context
    if not has_app_context():
        return None, None, False, 30.0, 3
    cfg, ext = current_app.config, current_app.extensions
    return (ext.get("connector_transport"), ext.get("connector_sleep"), cfg.get("CONNECTOR_ALLOW_NETWORK", False),
            parse_finite(cfg.get("CONNECTOR_HTTP_TIMEOUT", 30), field="CONNECTOR_HTTP_TIMEOUT", min=0.1, max=300),
            parse_int(cfg.get("CONNECTOR_MAX_RETRIES", 3), field="CONNECTOR_MAX_RETRIES", min=0, max=10))


class HttpClient:
    """client.get_json(url, params) with the HTTP cache, daily budget, rate limit and retries.
    Counts network requests in .requests and cache hits in .cache_hits. Set .ingest_run_id to
    link archived raw responses to an ingest run; .archived lists the archive files written.
    .fetched_times lists the fetched_at of every response returned, cache hits included (the
    entry's own time), so a caller can stamp data with when the source really answered."""

    backoff_base = 1.0
    backoff_cap = 60.0

    def __init__(self, connector, transport=None, sleep=None, max_retries: int | None = None,
                 timeout: float | None = None):
        self.connector = connector
        self._transport = transport
        self.sleep = sleep
        self._max_retries = max_retries
        self._timeout = timeout
        self.requests = 0        # network requests made (cache hits are not counted)
        self.cache_hits = 0
        self.bypass_cache = False  # True: always ask the network (still refreshes the cache)
        self.ingest_run_id = None
        self.archived = []
        self.fetched_times = []

    @property
    def max_body_bytes(self) -> int | None:
        return getattr(self.connector, "max_body_bytes", DEFAULT_MAX_BODY_BYTES)

    def oldest_fetched_since(self, mark: int) -> datetime | None:
        """Oldest fetched_at among responses returned after len(self.fetched_times) was `mark`."""
        times = [t for t in self.fetched_times[mark:] if t is not None]
        return min(times) if times else None

    def _settings(self):
        app_transport, app_sleep, allow, timeout, retries = _app_settings()
        transport = self._transport or app_transport or UrllibTransport(
            allow_network=allow, max_bytes=self.max_body_bytes,
            allowed_hosts=getattr(self.connector, "allowed_hosts", None))
        return (transport, self.sleep or app_sleep or time.sleep,
                self._timeout if self._timeout is not None else timeout,
                self._max_retries if self._max_retries is not None else retries)

    def backoff(self, attempt: int, retry_after: float | None) -> float:
        if retry_after is not None:
            return min(max(retry_after, 0.0), self.backoff_cap)
        return min(self.backoff_base * 2 ** (attempt - 1), self.backoff_cap)

    def get(self, url: str, params: dict | None = None) -> Response:
        transport, sleep, timeout, max_retries = self._settings()
        full = url + ("?" + urllib.parse.urlencode(params) if params else "")
        safe = self.connector.redact(full)
        cache = HttpCache.for_connector(self.connector)
        key = cache_key(self.connector.name, "GET", url, params) if cache else None
        if cache is not None and not self.bypass_cache:
            hit = cache.get(key)
            if hit is not None:
                self.cache_hits += 1
                log.debug("connector cache hit", extra={"connector": self.connector.name, "url": safe})
                self.fetched_times.append(hit.fetched_at)
                return hit
        attempt = 0
        while True:
            attempt += 1
            _spend_budget(self.connector)   # before waiting on the rate limit; nothing sent if spent
            if self.connector.rate_limit:
                shared_limiter_for(self.connector.name, self.connector.rate_limit).acquire()
            self.requests += 1
            try:
                resp = transport("GET", full, {"Accept": "application/json",
                                               "User-Agent": "hello-db-platform/1"}, timeout)
                cap = self.max_body_bytes
                if cap is not None and len(resp.body or b"") > cap:   # injected transports too
                    raise BodyTooLarge(f"response body is over the {cap} byte cap: {safe.split('?')[0]}")
                if resp.fetched_at is None:
                    resp.fetched_at = utcnow()
                path = archive_response(self.connector, safe, resp, ingest_run_id=self.ingest_run_id)
                if path:
                    self.archived.append(path)
                if resp.status in RETRY_STATUSES:
                    ra = resp.headers.get("retry-after")
                    raise RetryableError(f"HTTP {resp.status}", retry_after=_retry_after(ra))
                if cache is not None:
                    cache.put(key, safe, resp)
                self.fetched_times.append(resp.fetched_at)
                return resp
            except RetryableError as exc:
                if attempt > max_retries:
                    raise RetryableError(f"{exc} after {attempt} attempt(s): GET {safe}") from None
                delay = self.backoff(attempt, exc.retry_after)
                log.warning("connector request failed; retrying",
                            extra={"connector": self.connector.name, "url": safe, "error": str(exc),
                                   "attempt": attempt, "retry_in_s": delay})
                sleep(delay)

    def discard_cached(self, url: str, params: dict | None = None) -> bool:
        """Forget the cached response for this request, if any (see HttpCache.delete)."""
        cache = HttpCache.for_connector(self.connector)
        return bool(cache is not None and cache.delete(cache_key(self.connector.name, "GET", url, params)))

    def get_json(self, url: str, params: dict | None = None):
        resp = self.get(url, params)
        try:
            data = resp.json()
        except ValueError:
            raise ConnectorError(f"HTTP {resp.status}: response is not JSON") from None
        return resp.status, data
