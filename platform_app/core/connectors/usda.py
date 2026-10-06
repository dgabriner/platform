"""USDA NASS Quick Stats, https://quickstats.nass.usda.gov/api

Needs a free API key in USDA_NASS_API_KEY (https://quickstats.nass.usda.gov/api).
Without it the connector reports "not configured".

external_id is a query string of Quick Stats filters (no key), for example:
  commodity_desc=CORN&statisticcat_desc=PRICE RECEIVED&agg_level_desc=NATIONAL&freq_desc=MONTHLY
Observations come from api_GET; the period is built from year + reference_period_desc when
present, otherwise year alone (Jan 1).
"""
from datetime import date
from urllib.parse import parse_qsl, urlencode

from platform_app.core.connectors.base import Connector, ConnectorError, NotFound, Point, SeriesMeta
from platform_app.core.connectors.ratelimit import RateLimit
from platform_app.core.connectors.registry import register

_MONTHS = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
    "JANUARY": 1, "FEBRUARY": 2, "MARCH": 3, "APRIL": 4, "JUNE": 6,
    "JULY": 7, "AUGUST": 8, "SEPTEMBER": 9, "OCTOBER": 10, "NOVEMBER": 11, "DECEMBER": 12,
}


def _parse_filters(external_id: str) -> dict:
    text = (external_id or "").strip()
    if not text:
        raise NotFound("USDA NASS: empty query id")
    # Accept "a=b&c=d" or a single token treated as commodity_desc.
    if "=" not in text:
        return {"commodity_desc": text}
    filters = dict(parse_qsl(text, keep_blank_values=False))
    if not filters:
        raise NotFound(f"USDA NASS: unreadable query id {external_id!r}")
    return filters


def _period_date(row: dict) -> date | None:
    year = row.get("year")
    if not year:
        return None
    try:
        y = int(str(year).strip())
    except ValueError:
        return None
    ref = (row.get("reference_period_desc") or row.get("reference_period") or "").strip().upper()
    # "JAN", "JANUARY", "WEEK #12", "YEAR" -> month 1 when unknown month-like token
    month = 1
    for token, m in _MONTHS.items():
        if ref == token or ref.startswith(token + " "):
            month = m
            break
    return date(y, month, 1)


def _parse_value(raw) -> float | None:
    if raw is None:
        return None
    text = str(raw).strip().replace(",", "")
    if text in ("", "(D)", "(Z)", "(NA)", "(X)", "(S)"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


@register
class UsdaNassConnector(Connector):
    name = "usda"
    title = "USDA NASS Quick Stats"
    description = "US crop and livestock statistics: prices received, acreage, inventory, yields"
    env_key = "USDA_NASS_API_KEY"
    base_url = "https://quickstats.nass.usda.gov/api"
    rate_limit = RateLimit(15, 60)   # stay polite; NASS has no crisp published limit
    # https://quickstats.nass.usda.gov/api — free key; no crisp published rate, stay polite
    cache_ttl = 86400 * 7
    auth = "query:key"
    # Federal statistical data; see https://www.nass.usda.gov/Data_and_Statistics/
    license_note = (
        "Free API key (https://quickstats.nass.usda.gov/api). "
        "USDA NASS public data; cite NASS Quick Stats."
    )
    lookback_days = 365
    default_refresh_seconds = 86400 * 7

    def _get(self, path: str, filters: dict) -> dict:
        self.require_configured()
        params = {**filters, "key": self.api_key, "format": "JSON"}
        status, data = self.client.get_json(f"{self.base_url}/{path}", params)
        if status != 200 or not isinstance(data, dict):
            msg = self.redact(str(data if data is not None else f"HTTP {status}"))
            if status in (401, 403) or "key" in msg.lower():
                raise ConnectorError(f"USDA NASS rejected USDA_NASS_API_KEY: {msg}")
            raise ConnectorError(f"USDA NASS error (HTTP {status}): {msg}")
        err = data.get("error")
        if err:
            msg = self.redact(str(err))
            low = msg.lower()
            if "no data" in low or "not found" in low:
                raise NotFound(f"USDA NASS: {msg}")
            if "key" in low or "unauthor" in low or "forbidden" in low:
                raise ConnectorError(f"USDA NASS rejected USDA_NASS_API_KEY: {msg}")
            raise ConnectorError(f"USDA NASS error: {msg}")
        return data

    def fetch_series(self, external_id: str) -> SeriesMeta:
        filters = _parse_filters(external_id)
        data = self._get("api_GET", filters)
        rows = data.get("data") or []
        if not rows:
            raise NotFound(f"USDA NASS: no rows for {external_id!r}")
        row = rows[0]
        title = row.get("short_desc") or row.get("commodity_desc") or external_id
        units = row.get("unit_desc") or ""
        frequency = row.get("freq_desc") or ""
        meta = {
            "source_url": "https://quickstats.nass.usda.gov/",
            "query": urlencode(filters),
        }
        for key in ("commodity_desc", "statisticcat_desc", "agg_level_desc", "state_alpha",
                    "freq_desc", "domain_desc", "short_desc"):
            if row.get(key):
                meta[key] = row[key]
        return SeriesMeta(external_id=external_id, title=title, units=units,
                          frequency=frequency, metadata=meta)

    def fetch_observations(self, external_id: str, since: date | None = None) -> list[Point]:
        filters = _parse_filters(external_id)
        if since is not None:
            filters = {**filters, "year__GE": str(since.year)}
        data = self._get("api_GET", filters)
        rows = data.get("data") or []
        if not rows:
            raise NotFound(f"USDA NASS: no rows for {external_id!r}")
        points = []
        for row in rows:
            d = _period_date(row)
            val = _parse_value(row.get("Value") if "Value" in row else row.get("value"))
            if d is None or val is None:
                continue
            if since is not None and d < since:
                continue
            points.append(Point(d, val))
        # Collapse duplicates (same date) by keeping the last value seen.
        by_date = {}
        for p in sorted(points, key=lambda x: x.date):
            by_date[p.date] = p
        return list(by_date.values())
