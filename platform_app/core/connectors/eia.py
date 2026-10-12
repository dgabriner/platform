"""EIA Open Data API v2, https://www.eia.gov/opendata/

Needs a free API key in EIA_API_KEY (https://www.eia.gov/opendata/register.php).
Without it the connector reports "not configured" and every refresh is logged as
not_configured.

external_id is an EIA series id such as PET.EMM_EPM0_PTE_NUS_DPG.W. Metadata and
observations both come from GET /v2/seriesid/{id}.
"""
from datetime import date
from urllib.parse import quote

from platform_app.core.connectors.base import Connector, ConnectorError, NotFound, Point, SeriesMeta
from platform_app.core.connectors.ratelimit import RateLimit
from platform_app.core.connectors.registry import register
from platform_app.core.numbers import NotFiniteError, finite_or_skip


@register
class EiaConnector(Connector):
    name = "eia"
    title = "EIA (U.S. Energy Information Administration)"
    description = "US energy series: petroleum, natural gas, electricity, coal, renewables"
    env_key = "EIA_API_KEY"
    base_url = "https://api.eia.gov/v2"
    rate_limit = RateLimit(4, 1)   # keep under EIA's published per-second budget
    # https://www.eia.gov/opendata/ : register for free key; stay under published rate
    # No published daily quota; https://www.eia.gov/opendata/faqs.php says stay under ~9,000
    # requests/hour and 5/second. One hour of that is a generous daily budget for this app.
    daily_budget = 9000
    # HTTP cache: identical requests within 10 minutes reuse the response; far under the daily refresh.
    cache_ttl = 600
    auth = "query:api_key"
    # https://www.eia.gov/about/copyrights_reuse.php
    license_note = (
        "Free API key (https://www.eia.gov/opendata/register.php). "
        "US gov data; reuse per https://www.eia.gov/about/copyrights_reuse.php"
    )
    lookback_days = 30
    page_size = 5000

    def _get_seriesid(self, external_id: str, **params):
        self.require_configured()
        # Encode the series id in the path; EIA rejects empty or missing ids with 404/400.
        path_id = external_id.strip()
        if not path_id:
            raise NotFound("EIA: empty series id")
        # Encode every path character so dots and slashes cannot alter the path.
        encoded = quote(path_id, safe="")
        status, data = self.client.get_json(
            f"{self.base_url}/seriesid/{encoded}",
            {**params, "api_key": self.api_key},
        )
        if status == 404:
            raise NotFound(f"EIA: series {external_id!r} not found")
        if status != 200 or not isinstance(data, dict):
            msg = self.redact(str(data if data is not None else f"HTTP {status}"))
            if "api_key" in msg.lower() or status in (401, 403):
                raise ConnectorError(f"EIA rejected EIA_API_KEY: {msg}")
            raise ConnectorError(f"EIA error (HTTP {status}): {msg}")
        resp = data.get("response") if isinstance(data.get("response"), dict) else None
        if resp is None:
            raise ConnectorError(f"EIA: unexpected payload for {external_id!r}")
        err = resp.get("error") or data.get("error")
        if err:
            msg = self.redact(str(err))
            if "not found" in msg.lower() or "invalid" in msg.lower():
                raise NotFound(f"EIA: {msg}")
            raise ConnectorError(f"EIA error: {msg}")
        return resp

    def fetch_series(self, external_id: str) -> SeriesMeta:
        # One row is enough for metadata; EIA returns newest-first by default.
        resp = self._get_seriesid(external_id, length=1, offset=0)
        rows = resp.get("data") or []
        row = rows[0] if rows else {}
        title = (row.get("series-description") or row.get("seriesDescription")
                 or resp.get("description") or external_id)
        units = row.get("units") or resp.get("units") or ""
        frequency = resp.get("frequency") or row.get("frequency") or ""
        meta = {
            "frequency": frequency,
            "units": units,
            "source_url": f"https://www.eia.gov/opendata/browser/?series={external_id}",
        }
        for key in ("duoarea", "area-name", "product", "product-name", "process", "process-name"):
            if key in row:
                meta[key] = row[key]
        return SeriesMeta(external_id=external_id, title=title, units=units,
                          frequency=frequency, metadata=meta)

    def fetch_observations(self, external_id: str, since: date | None = None) -> list[Point]:
        params = {"length": self.page_size, "offset": 0}
        if since is not None:
            params["start"] = since.isoformat()
        points, offset = [], 0
        while True:
            params["offset"] = offset
            resp = self._get_seriesid(external_id, **params)
            batch = resp.get("data") or []
            for o in batch:
                raw = o.get("value")
                if raw is None or raw == "" or raw == "null":
                    continue
                period = o.get("period") or o.get("date")
                if not period:
                    continue
                try:
                    # EIA periods are YYYY, YYYY-MM, or YYYY-MM-DD; normalize to a date.
                    text = str(period)
                    if len(text) == 4:
                        d = date(int(text), 1, 1)
                    elif len(text) == 7:
                        y, m = text.split("-")
                        d = date(int(y), int(m), 1)
                    else:
                        d = date.fromisoformat(text[:10])
                    value = finite_or_skip(raw, field="value", source="eia")
                    if value is None:
                        continue
                    points.append(Point(d, value))
                except (TypeError, NotFiniteError, ValueError):
                    raise ConnectorError(f"EIA: unreadable observation {o!r}") from None
            total = int(resp.get("total") or 0)
            offset += len(batch)
            if not batch or offset >= total or len(batch) < self.page_size:
                break
        points.sort(key=lambda p: p.date)
        return points
