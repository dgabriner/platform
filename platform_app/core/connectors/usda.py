"""USDA NASS Quick Stats, https://quickstats.nass.usda.gov/api

Needs a free API key in USDA_NASS_API_KEY (https://quickstats.nass.usda.gov/api).
Without it the connector reports "not configured".

external_id is a query string of Quick Stats filters (no key), for example:
  commodity_desc=CORN&statisticcat_desc=PRICE RECEIVED&agg_level_desc=NATIONAL&freq_desc=MONTHLY
Observations come from api_GET. Rows must share one short_desc, agg_level_desc,
state_alpha, freq_desc, location_desc, domain_desc and domaincat_desc (mixed queries
are rejected). Weekly rows use week_ending; monthly use reference_period_desc; only
the exact reference_period_desc YEAR is treated as annual (Jan 1). Duplicate dates
raise an error instead of silently keeping the last value.
"""
from datetime import date
from urllib.parse import parse_qsl, urlencode

from platform_app.core.connectors.base import Connector, ConnectorError, NotFound, Point, SeriesMeta
from platform_app.core.connectors.ratelimit import RateLimit
from platform_app.core.connectors.registry import register
from platform_app.core.numbers import NotFiniteError, finite_or_skip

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


_SERIES_KEYS = ("short_desc", "agg_level_desc", "state_alpha", "freq_desc",
                "location_desc", "domain_desc", "domaincat_desc")


def _series_identity(row: dict) -> tuple:
    return tuple((row.get(k) or "").strip() for k in _SERIES_KEYS)


def _assert_homogeneous(rows: list[dict]) -> None:
    """Reject a Quick Stats payload that mixes statistics into one series."""
    if not rows:
        return
    first = _series_identity(rows[0])
    for row in rows[1:]:
        if _series_identity(row) != first:
            raise ConnectorError(
                "USDA NASS: query mixes series "
                f"(expected identity={first!r}; got {_series_identity(row)!r}). "
                "Tighten the filters so every row matches."
            )


def _period_date(row: dict) -> date | None:
    """Date one observation. Weekly prefers week_ending; monthly uses month tokens; exact YEAR is Jan 1."""
    freq = (row.get("freq_desc") or "").strip().upper()
    ref_raw = (row.get("reference_period_desc") or row.get("reference_period") or "").strip()
    ref = ref_raw.upper()

    # Weekly: use the week-ending calendar date when present.
    if freq.startswith("WEEK") or ref.startswith("WEEK"):
        ending = (row.get("week_ending") or row.get("week_ending_date") or "").strip()
        if ending:
            try:
                return date.fromisoformat(ending[:10])
            except ValueError:
                return None
        return None

    year = row.get("year")
    if not year:
        return None
    try:
        y = int(str(year).strip())
    except ValueError:
        return None

    # Only the exact token YEAR is annual. MARKETING YEAR / YEAR - AUG FORECAST must not
    # land on Jan 1 next to a final YEAR row.
    if ref == "YEAR":
        return date(y, 1, 1)
    if "YEAR" in ref:
        raise ConnectorError(
            f"USDA NASS: annual vintage {ref_raw!r} is not final YEAR; "
            "filter reference_period_desc=YEAR (or pick one vintage)."
        )

    month = None
    for token, m in _MONTHS.items():
        if ref == token or ref.startswith(token + " "):
            month = m
            break
    if month is None:
        return None
    return date(y, month, 1)


def _parse_value(raw) -> float | None:
    if raw is None:
        return None
    text = str(raw).strip().replace(",", "")
    if text in ("", "(D)", "(Z)", "(NA)", "(X)", "(S)"):
        return None
    try:
        return finite_or_skip(text, field="value", source="usda")
    except NotFiniteError:
        return None


@register
class UsdaNassConnector(Connector):
    name = "usda"
    title = "USDA NASS Quick Stats"
    description = "US crop and livestock statistics: prices received, acreage, inventory, yields"
    env_key = "USDA_NASS_API_KEY"
    base_url = "https://quickstats.nass.usda.gov/api"
    rate_limit = RateLimit(15, 60)   # stay polite; NASS has no crisp published limit
    # https://quickstats.nass.usda.gov/api : free key; no crisp published rate, stay polite
    # No published daily quota; 1,000 requests/day is far more than weekly crop series need.
    daily_budget = 1000
    # HTTP cache: identical queries within an hour reuse the response; far under the weekly refresh.
    cache_ttl = 3600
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
        _assert_homogeneous(rows)
        row = rows[0]
        title = row.get("short_desc") or row.get("commodity_desc") or external_id
        units = row.get("unit_desc") or ""
        frequency = row.get("freq_desc") or ""
        meta = {
            "source_url": "https://quickstats.nass.usda.gov/",
            "query": urlencode(filters),
        }
        for key in ("commodity_desc", "statisticcat_desc", "agg_level_desc", "state_alpha",
                    "freq_desc", "domain_desc", "domaincat_desc", "location_desc", "short_desc"):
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
        _assert_homogeneous(rows)
        points = []
        for row in rows:
            d = _period_date(row)
            val = _parse_value(row.get("Value") if "Value" in row else row.get("value"))
            if d is None or val is None:
                continue
            if since is not None and d < since:
                continue
            points.append(Point(d, val))
        # Duplicate dates mean the query still mixes numbers; refuse to pick a winner.
        by_date: dict[date, Point] = {}
        for p in sorted(points, key=lambda x: x.date):
            if p.date in by_date and by_date[p.date].value != p.value:
                raise ConnectorError(
                    f"USDA NASS: duplicate date {p.date.isoformat()} with different values "
                    f"({by_date[p.date].value} vs {p.value}); tighten the filters."
                )
            by_date[p.date] = p
        return list(by_date.values())
