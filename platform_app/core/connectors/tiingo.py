"""Tiingo end-of-day prices, https://www.tiingo.com/documentation/general/overview

Needs a free Starter API token in TIINGO_API_KEY (signup at https://www.tiingo.com/;
no card for the free Starter plan). Without it the connector reports "not configured".

external_id is a ticker symbol such as AAPL. Metadata from /tiingo/daily/{ticker};
observations from /tiingo/daily/{ticker}/prices (adjClose when present, else close).
The token is sent as the `token` query param so the shared HttpClient needs no header change.
"""
import re
from datetime import date
from urllib.parse import quote

from platform_app.core.connectors.base import Connector, ConnectorError, NotFound, Point, SeriesMeta
from platform_app.core.connectors.ratelimit import RateLimit
from platform_app.core.connectors.registry import register
from platform_app.core.numbers import NotFiniteError, finite_or_skip

_TICKER_RE = re.compile(r"^[A-Z0-9.\-]{1,12}$")


@register
class TiingoConnector(Connector):
    name = "tiingo"
    title = "Tiingo"
    description = "End-of-day US equities and ETFs (free Starter plan; attribution required)"
    env_key = "TIINGO_API_KEY"
    base_url = "https://api.tiingo.com/tiingo"
    rate_limit = RateLimit(40, 3600)   # free Starter ~50/hour; leave headroom
    # https://www.tiingo.com/documentation/general/overview : Starter ~50 req/hour
    # Free Starter: 50 requests/hour, 1,000/day, 500 unique symbols/month (https://www.tiingo.com/pricing)
    daily_budget = 1000
    # HTTP cache: identical requests within 15 minutes reuse the response, sparing the hourly
    # limit on retries and reruns; far under the daily refresh, so the next close is seen.
    cache_ttl = 900
    auth = "query:token"
    # Free Starter needs attribution; paid plans differ. https://www.tiingo.com/about/terms
    license_note = (
        "Free Starter token (no card) at https://www.tiingo.com/; attribution required. "
        "Terms: https://www.tiingo.com/about/terms"
    )
    lookback_days = 14

    def _normalize_ticker(self, external_id: str) -> str:
        ticker = (external_id or "").strip().upper()
        if not ticker:
            raise NotFound("Tiingo: empty ticker")
        if not _TICKER_RE.match(ticker):
            raise NotFound(f"Tiingo: ticker {external_id!r} must match ticker pattern")
        return ticker

    def _get(self, path: str, **params):
        self.require_configured()
        status, data = self.client.get_json(
            f"{self.base_url}/{path}",
            {**params, "token": self.api_key},
        )
        if status == 404:
            raise NotFound(f"Tiingo: {path!r} not found")
        if status in (401, 403):
            msg = self.redact(str(data if data is not None else f"HTTP {status}"))
            raise ConnectorError(f"Tiingo rejected TIINGO_API_KEY: {msg}")
        if status != 200:
            msg = self.redact(str(data if data is not None else f"HTTP {status}"))
            raise ConnectorError(f"Tiingo error (HTTP {status}): {msg}")
        return data

    def fetch_series(self, external_id: str) -> SeriesMeta:
        ticker = self._normalize_ticker(external_id)
        data = self._get(f"daily/{quote(ticker, safe='')}")
        if isinstance(data, list):
            data = data[0] if data else {}
        if not isinstance(data, dict) or not data:
            raise NotFound(f"Tiingo: ticker {ticker!r} not found")
        title = data.get("name") or ticker
        meta = {
            "ticker": data.get("ticker", ticker),
            "exchangeCode": data.get("exchangeCode"),
            "startDate": data.get("startDate"),
            "endDate": data.get("endDate"),
            "source_url": f"https://www.tiingo.com/quote/{ticker}",
        }
        return SeriesMeta(external_id=ticker, title=title, units="USD",
                          frequency="Daily", metadata={k: v for k, v in meta.items() if v})

    def fetch_observations(self, external_id: str, since: date | None = None) -> list[Point]:
        ticker = self._normalize_ticker(external_id)
        params = {}
        if since is not None:
            params["startDate"] = since.isoformat()
        data = self._get(f"daily/{quote(ticker, safe='')}/prices", **params)
        if not isinstance(data, list):
            raise ConnectorError(f"Tiingo: unexpected prices payload for {ticker!r}")
        points = []
        for row in data:
            raw = row.get("adjClose")
            if raw is None:
                raw = row.get("close")
            if raw is None:
                continue
            text = str(row.get("date") or "")[:10]
            try:
                value = finite_or_skip(raw, field="value", source="tiingo")
                if value is None:
                    continue
                points.append(Point(date.fromisoformat(text), value))
            except (TypeError, NotFiniteError, ValueError):
                raise ConnectorError(f"Tiingo: unreadable observation {row!r}") from None
        points.sort(key=lambda p: p.date)
        return points
