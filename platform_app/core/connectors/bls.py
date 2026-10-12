"""BLS (U.S. Bureau of Labor Statistics) Public Data API, https://www.bls.gov/developers/

Works with no key. Without BLS_API_KEY the connector uses the public Version 1.0 API
(https://api.bls.gov/publicAPI/v1, 25 queries per day, 10 years per query, no catalog). With
BLS_API_KEY set (free registration: https://data.bls.gov/registrationEngine/) it uses Version
2.0 (https://api.bls.gov/publicAPI/v2, 500 queries per day, 20 years per query) and sends the
key as the `registrationkey` query parameter, which also returns catalog metadata (series
title, seasonality, survey). Limits: https://www.bls.gov/developers/api_faqs.htm

external_id is a BLS series id such as CUUR0000SA0 (CPI-U, all items, U.S. city average, not
seasonally adjusted). Ids are upper case letters, digits, "_", "-" and "#". Both metadata and
observations come from the Single Series GET signature, GET /timeseries/data/{id}, with
startyear/endyear for a window of years (https://www.bls.gov/developers/api_signature_v2.htm).

Periods: M01..M12 are months (first day of the month), Q01..Q04 quarters (first day of the
quarter), S01/S02 half years (Jan 1, Jul 1), A01 the year (Jan 1). Annual averages inside a
monthly, quarterly or semiannual series (M13, Q05, S03) are skipped so they never land on a
month. A value of "-" (not available) is skipped.

BLS answers most errors with HTTP 200 and a status/message pair: "Series does not exist" and
"Invalid Series" raise NotFound; the vendor's own daily threshold raises BudgetExhausted (the
run is stored as budget_exhausted); a rejected key raises ConnectorError. Because they are
HTTP 200, the HTTP cache has already stored them; _get drops them again with
client.discard_cached() so the next request asks BLS ("does not exist" and "Invalid Series"
answers stay cached; "Invalid Series" comes with status REQUEST_NOT_PROCESSED).
"""
import re
from datetime import date
from urllib.parse import quote

from platform_app.core.connectors.base import (
    BudgetExhausted, Connector, ConnectorError, NotFound, Point, SeriesMeta,
)
from platform_app.core.connectors.ratelimit import RateLimit
from platform_app.core.connectors.registry import register
from platform_app.core.numbers import NotFiniteError, finite_or_skip
from platform_app.core.utils import utcnow

SERIES_ID_RE = re.compile(r"[A-Z0-9_#-]{1,64}")   # BLS: no lower case, no other special characters
EARLIEST_YEAR = 1913                                # oldest BLS data (CPI starts in 1913)
MISSING_VALUES = {"", "-", "(NA)", "NA", "N/A"}
FREQUENCIES = {"M": "Monthly", "Q": "Quarterly", "S": "Semiannual", "A": "Annual"}
CATALOG_KEYS = ("series_title", "seasonality", "survey_name", "survey_abbreviation", "measure_data_type",
                "area", "item", "commerce_industry", "occupation", "base_period")
NOT_FOUND_MARKERS = ("does not exist", "invalid series")
# BLS's bad-key wording: "The key provided by the User is invalid." Some answers echo the key
# between "key" and "provided" (redacted before matching), so allow a short gap without a ";"
# (messages are joined with "; "). A series id such as X-KEY or CUUR0000KEY never matches.
KEY_ERROR_RE = re.compile(r"\bthe key\b[^;]{0,200}?\bprovided by the user is invalid\b")


def _this_year() -> int:
    return utcnow().year


def period_date(year, period) -> date | None:
    """Date of one BLS observation, or None for an annual average inside a sub-annual series
    (M13, Q05, S03). Raises ConnectorError for a period this connector does not know."""
    try:
        y = int(str(year).strip())
    except (TypeError, ValueError):
        raise ConnectorError(f"BLS: unreadable year {year!r}") from None
    p = str(period or "").strip().upper()
    m = re.fullmatch(r"([MQSA])(\d{2})", p)
    if not m:
        raise ConnectorError(f"BLS: unknown period {period!r}")
    kind, n = m.group(1), int(m.group(2))
    if kind == "M" and 1 <= n <= 12:
        return date(y, n, 1)
    if kind == "Q" and 1 <= n <= 4:
        return date(y, 3 * n - 2, 1)
    if kind == "S" and n in (1, 2):
        return date(y, 1 if n == 1 else 7, 1)
    if kind == "A" and n == 1:
        return date(y, 1, 1)
    if (kind, n) in (("M", 13), ("Q", 5), ("S", 3)):
        return None   # annual average: not a point of this series' frequency
    raise ConnectorError(f"BLS: unknown period {period!r}")


def parse_points(rows) -> list[Point]:
    """Points from a series' `data` list, oldest first. Pure: no HTTP."""
    if not isinstance(rows, list):
        raise ConnectorError("BLS: series data is not a list")
    by_date: dict[date, Point] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ConnectorError(f"BLS: unreadable observation {row!r}")
        d = period_date(row.get("year"), row.get("period"))
        if d is None:
            continue
        raw = str(row.get("value") if row.get("value") is not None else "").strip().replace(",", "")
        if raw in MISSING_VALUES:
            continue
        try:
            value = finite_or_skip(raw, field="value", source="bls")
        except NotFiniteError:
            raise ConnectorError(f"BLS: unreadable observation {row!r}") from None
        if value is None:
            continue
        if d in by_date and by_date[d].value != value:
            raise ConnectorError(f"BLS: two different values for {d.isoformat()} ({by_date[d].value} vs {value})")
        by_date[d] = Point(d, value)
    return sorted(by_date.values(), key=lambda p: p.date)


def frequency_of(rows) -> str:
    kinds = {str(r.get("period") or "")[:1].upper() for r in rows if isinstance(r, dict)}
    kinds = {k for k in kinds if k in FREQUENCIES}
    return FREQUENCIES[kinds.pop()] if len(kinds) == 1 else ""


@register
class BlsConnector(Connector):
    name = "bls"
    title = "BLS (U.S. Bureau of Labor Statistics)"
    description = "US labor and price series: CPI, PPI, employment, unemployment, wages, productivity"
    env_key = "BLS_API_KEY"            # optional: without it the public v1 API is used
    base_url = "https://api.bls.gov/publicAPI"
    # https://www.bls.gov/developers/api_faqs.htm : 50 requests per 10 seconds (v1 and v2); stay under.
    rate_limit = RateLimit(40, 10)
    # Same page: daily query limit 25 unregistered (v1), 500 registered (v2). daily_budget is the
    # no-key tier; budget_limit below raises it to 500 when BLS_API_KEY is set.
    daily_budget = 25
    registered_daily_budget = 500
    # HTTP cache: identical requests within an hour reuse the response. BLS publishes monthly,
    # and the v1 budget is small, so an hour costs nothing in freshness.
    cache_ttl = 3600
    auth = "query:registrationkey"     # only when BLS_API_KEY is set; v1 sends no key
    # https://www.bls.gov/opub/copyright-information.htm and https://www.bls.gov/developers/termsOfService.htm
    license_note = (
        "No key needed (v1, 25 queries/day); free key for v2 (https://data.bls.gov/registrationEngine/). "
        "US gov data, public domain; cite BLS and the retrieval date. "
        "Terms: https://www.bls.gov/developers/termsOfService.htm"
    )
    # Re-read a year before the newest stored value: BLS revises seasonally adjusted series and
    # recent payroll months. Windows are whole years, so this is one request per refresh.
    lookback_days = 366

    # --- key optional ----------------------------------------------------------------
    def is_configured(self) -> bool:
        return True   # v1 needs no key

    @property
    def api_version(self) -> str:
        return "v2" if self.api_key else "v1"

    @property
    def api_url(self) -> str:
        return f"{self.base_url}/{self.api_version}/timeseries/data"

    @property
    def max_years(self) -> int:
        return 20 if self.api_key else 10   # years per query, v2 and v1

    @property
    def budget_limit(self) -> int | None:
        overrides = self.config.get("CONNECTOR_DAILY_BUDGETS") or {}
        if isinstance(overrides, dict) and self.name in overrides:
            return super().budget_limit
        return self.registered_daily_budget if self.api_key else self.daily_budget

    def status(self) -> dict:
        st = super().status()
        st["api_version"] = self.api_version
        st["message"] = ("ready: BLS_API_KEY set, using v2 (500 queries/day, 20 years per query)"
                         if self.api_key else
                         "ready without a key: public v1 (25 queries/day, 10 years per query); "
                         "set BLS_API_KEY for v2")
        return st

    # --- HTTP ------------------------------------------------------------------------
    def _series_url(self, external_id: str) -> str:
        sid = (external_id or "").strip()
        if not SERIES_ID_RE.fullmatch(sid):
            raise NotFound(f"BLS: {external_id!r} is not a BLS series id (upper case letters, digits, _ - #)")
        return f"{self.api_url}/{quote(sid, safe='')}"

    def _get(self, external_id: str, **params) -> tuple[dict, list[Point]]:
        """The series entry ({"seriesID", "data", maybe "catalog"}) and its parsed points."""
        url = self._series_url(external_id)
        if self.api_key:
            params["registrationkey"] = self.api_key
        try:
            resp = self.client.get(url, params)
            try:
                data = resp.json()
            except ValueError:   # a maintenance page, or a plain-text 401/403
                if resp.status not in (401, 403, 404):
                    raise ConnectorError(f"BLS: HTTP {resp.status}: response is not JSON") from None
                data = None
            entry = self._series_entry(external_id.strip(), resp.status, data)
            return entry, parse_points(entry["data"])   # inside the try: bad rows are not kept cached
        except NotFound:
            raise   # a missing series stays missing: keeping that answer cached is fine
        except ConnectorError:
            # BLS sends errors (daily threshold, bad key, server trouble) as HTTP 200, which the
            # HTTP cache has already stored; drop it so the next request asks BLS again.
            self.client.discard_cached(url, params)
            raise

    def _series_entry(self, sid: str, status: int, data) -> dict:
        if status == 404:
            raise NotFound(f"BLS: series {sid!r} not found")
        if status != 200 or not isinstance(data, dict):
            msg = self.redact(str(data if data is not None else f"HTTP {status}"))[:500]
            if status in (401, 403):
                raise ConnectorError(f"BLS rejected BLS_API_KEY (HTTP {status}): {msg}")
            raise ConnectorError(f"BLS error (HTTP {status}): {msg}")
        messages = data.get("message") or []
        msg = self.redact("; ".join(str(m) for m in messages) if isinstance(messages, list) else str(messages))
        low = msg.lower()
        if data.get("status") == "REQUEST_NOT_PROCESSED":
            if "threshold" in low:   # BLS's own daily limit (per key, or per address without one)
                raise BudgetExhausted(f"BLS daily query limit reached ({self.api_version}): {msg}")
            # Key before NotFound (P1.19): NotFound stays cached, so a bad key must never be
            # stored as a missing series. KEY_ERROR_RE needs BLS's full phrase, so X-KEY is safe.
            if KEY_ERROR_RE.search(low):   # "The key provided by the User is invalid."
                raise ConnectorError(f"BLS rejected BLS_API_KEY: {msg}")
            if any(marker in low for marker in NOT_FOUND_MARKERS):   # "Invalid Series for Series ..."
                raise NotFound(f"BLS: {msg}")
            raise ConnectorError(f"BLS did not process the request: {msg or 'no message'}")
        if data.get("status") != "REQUEST_SUCCEEDED":
            raise ConnectorError(f"BLS: unexpected status {data.get('status')!r}: {msg}")
        if any(marker in low for marker in NOT_FOUND_MARKERS):
            raise NotFound(f"BLS: {msg}")
        results = data.get("Results")
        if isinstance(results, list):   # the docs show both {"series": [...]} and [{"series": [...]}]
            results = results[0] if results and isinstance(results[0], dict) else {}
        series = results.get("series") if isinstance(results, dict) else None
        if not isinstance(series, list):
            raise ConnectorError(f"BLS: unexpected payload for {sid!r} (no Results.series)")
        entry = next((s for s in series if isinstance(s, dict) and s.get("seriesID") == sid), None)
        if entry is None:
            raise ConnectorError(f"BLS: series {sid!r} missing from the response")
        if not isinstance(entry.get("data"), list):
            raise ConnectorError(f"BLS: series {sid!r} has no data list")
        return entry

    # --- the interface ---------------------------------------------------------------
    def fetch_series(self, external_id: str) -> SeriesMeta:
        # The Single Series signature returns the last three years: enough to see the frequency.
        params = {"catalog": "true"} if self.api_key else {}   # catalog is v2 only
        entry, _ = self._get(external_id, **params)
        sid = entry.get("seriesID") or external_id.strip()
        rows = entry["data"]
        if not rows:
            raise NotFound(f"BLS: no recent data for series {sid!r}")
        catalog = entry.get("catalog") if isinstance(entry.get("catalog"), dict) else {}
        meta = {"source_url": f"https://data.bls.gov/timeseries/{sid}", "api_version": self.api_version}
        for key in CATALOG_KEYS:
            value = catalog.get(key)
            if isinstance(value, str) and value:
                meta[key] = value[:300]
        frequency = frequency_of(rows)
        return SeriesMeta(external_id=sid, title=catalog.get("series_title") or sid,
                          units=catalog.get("measure_data_type") or "", frequency=frequency, metadata=meta)

    def _window(self, external_id: str, start: int, end: int) -> list[Point]:
        return self._get(external_id, startyear=str(start), endyear=str(end))[1]

    def fetch_observations(self, external_id: str, since: date | None = None) -> list[Point]:
        """Windows of at most max_years years. With `since`, from since.year up to this year.
        Without it (all history), backwards from this year until a window comes back empty
        after data was found, or EARLIEST_YEAR is reached."""
        self._series_url(external_id)   # reject a bad id before any request
        this_year, span = _this_year(), self.max_years
        points: list[Point] = []
        if since is not None:
            start = max(since.year, EARLIEST_YEAR)
            while start <= this_year:
                end = min(start + span - 1, this_year)
                points.extend(self._window(external_id, start, end))
                start = end + 1
        else:
            end = this_year
            while end >= EARLIEST_YEAR:
                start = max(end - span + 1, EARLIEST_YEAR)
                batch = self._window(external_id, start, end)
                if not batch and points:
                    break   # past the first observation
                points.extend(batch)
                end = start - 1
        by_date = {p.date: p for p in points}   # windows do not overlap; keep one point per date
        return sorted((p for p in by_date.values() if since is None or p.date >= since), key=lambda p: p.date)
