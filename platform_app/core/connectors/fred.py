"""FRED (Federal Reserve Bank of St. Louis), https://fred.stlouisfed.org/docs/api/fred/

Needs a free API key in FRED_API_KEY. Without it the connector reports "not configured"
and every refresh is logged as not_configured; nothing else in the app changes.

Endpoints used: fred/series (metadata) and fred/series/observations (values, paged by
limit/offset). FRED marks missing values with "."; those dates are skipped.
"""
from datetime import date

from platform_app.core.connectors.base import Connector, ConnectorError, NotFound, Point, SeriesMeta
from platform_app.core.connectors.ratelimit import RateLimit
from platform_app.core.connectors.registry import register
from platform_app.core.numbers import NotFiniteError, finite_or_skip


@register
class FredConnector(Connector):
    name = "fred"
    title = "FRED (St. Louis Fed)"
    description = "US and international macro series: rates, inflation, GDP, spreads, commodities"
    env_key = "FRED_API_KEY"
    base_url = "https://api.stlouisfed.org/fred"
    rate_limit = RateLimit(100, 60)   # FRED allows 120 requests per minute per key
    # https://fred.stlouisfed.org/docs/api/fred/ : 120 req/min; daily series rarely need sub-day refresh
    # No published daily quota (only the per-minute one); cap the day well below 120/min * 24h.
    daily_budget = 10000
    # HTTP cache: identical requests within 10 minutes reuse the response; far under the daily
    # refresh, so new releases are seen.
    cache_ttl = 600
    auth = "query:api_key"
    # https://fredaccount.stlouisfed.org/apikeys and https://fred.stlouisfed.org/legal/
    license_note = (
        "Free API key required. Cite FRED / St. Louis Fed. "
        "Terms: https://fred.stlouisfed.org/legal/"
    )
    lookback_days = 90                # re-read recent history so revisions are picked up
    page_size = 100000                # FRED's maximum `limit`

    def _get(self, path: str, **params):
        self.require_configured()
        status, data = self.client.get_json(f"{self.base_url}/{path}",
                                            {**params, "api_key": self.api_key, "file_type": "json"})
        if status != 200 or not isinstance(data, dict) or "error_code" in data:
            msg = (data or {}).get("error_message") if isinstance(data, dict) else None
            msg = self.redact(str(msg or f"HTTP {status}"))
            if "does not exist" in msg:
                raise NotFound(f"FRED: {msg}")
            if "api_key" in msg:
                raise ConnectorError(f"FRED rejected FRED_API_KEY: {msg}")
            raise ConnectorError(f"FRED error (HTTP {status}): {msg}")
        return data

    def fetch_series(self, external_id: str) -> SeriesMeta:
        data = self._get("series", series_id=external_id)
        rows = data.get("seriess") or []
        if not rows:
            raise NotFound(f"FRED: series {external_id!r} not found")
        s = rows[0]
        keep = ("frequency_short", "units_short", "seasonal_adjustment", "seasonal_adjustment_short",
                "observation_start", "observation_end", "last_updated", "popularity", "notes")
        meta = {k: s[k] for k in keep if k in s}
        meta["source_url"] = f"https://fred.stlouisfed.org/series/{s.get('id', external_id)}"
        return SeriesMeta(external_id=s.get("id", external_id), title=s.get("title", ""),
                          units=s.get("units", ""), frequency=s.get("frequency", ""), metadata=meta)

    def fetch_observations(self, external_id: str, since: date | None = None) -> list[Point]:
        params = {"series_id": external_id, "sort_order": "asc", "limit": self.page_size}
        if since is not None:
            params["observation_start"] = since.isoformat()
        points, offset = [], 0
        while True:
            data = self._get("series/observations", **params, offset=offset)
            batch = data.get("observations") or []
            for o in batch:
                raw = (o.get("value") or "").strip()
                if raw in ("", "."):
                    continue
                try:
                    value = finite_or_skip(raw, field="value", source="fred")
                    if value is None:
                        continue
                    points.append(Point(date.fromisoformat(o["date"]), value))
                except (KeyError, NotFiniteError, ValueError):
                    raise ConnectorError(f"FRED: unreadable observation {o!r}") from None
            offset += len(batch)
            if not batch or offset >= int(data.get("count") or 0):
                return points
