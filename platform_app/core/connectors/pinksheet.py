"""World Bank Pink Sheet: monthly commodity prices from a public Excel workbook.

No API key. Downloads one monthly workbook and parses commodity columns. Offline tests
use tests/fixtures/pinksheet/monthly_sample.xlsx via FakeTransport (never the network).

external_id is a Pink Sheet column code such as CRUDE_BRENT or WHEAT_US_HRW (see SERIES).
Live URL defaults to the World Bank CMO historical monthly file (doc id changes each
edition); override with PINKSHEET_WORKBOOK_URL, https on thedocs.worldbank.org only.

Terms: World Bank open data; cite the Pink Sheet and retrieval date
(https://www.worldbank.org/en/research/commodity-markets).
"""
from __future__ import annotations

import logging
import re
from datetime import date

from platform_app.core.connectors.base import Connector, ConnectorError, NotFound, PermanentError, Point, SeriesMeta
from platform_app.core.connectors.ratelimit import RateLimit
from platform_app.core.connectors.registry import register
from platform_app.core.connectors.xlsx_lite import MAX_BODY_BYTES, read_sheet_rows
from platform_app.core.numbers import NotFiniteError, parse_finite

log = logging.getLogger("platform.connectors")

# Stable short ids used as series.external_id. Titles and units follow the Pink Sheet's own
# labels ($/kg for cocoa, coffee, sugar, cotton; $/dmtu for iron ore; $/mt for metals, grains).
# DIESEL_US is not a Pink Sheet column (fixture only); real diesel belongs to EIA.
SERIES: dict[str, dict] = {
    "CRUDE_BRENT": {"title": "Crude oil, Brent", "units": "USD/bbl", "category": "energy"},
    "CRUDE_WTI": {"title": "Crude oil, WTI", "units": "USD/bbl", "category": "energy"},
    "NGAS_US": {"title": "Natural gas, US", "units": "USD/mmbtu", "category": "energy"},
    "DIESEL_US": {"title": "Diesel, US gulf", "units": "USD/gal", "category": "energy"},
    "WHEAT_US_HRW": {"title": "Wheat, US HRW", "units": "USD/mt", "category": "grains"},
    "MAIZE": {"title": "Maize", "units": "USD/mt", "category": "grains"},
    "SOYBEANS": {"title": "Soybeans", "units": "USD/mt", "category": "oils"},
    "RICE_05": {"title": "Rice, Thai 5%", "units": "USD/mt", "category": "grains"},
    "SUGAR_WLD": {"title": "Sugar, world", "units": "USD/kg", "category": "sweeteners"},
    "COCOA": {"title": "Cocoa", "units": "USD/kg", "category": "sweeteners"},
    "COFFEE_ARABICA": {"title": "Coffee, Arabica", "units": "USD/kg", "category": "softs"},
    "COTTON_A_INDEX": {"title": "Cotton, A Index", "units": "USD/kg", "category": "softs"},
    "COPPER": {"title": "Copper", "units": "USD/mt", "category": "metals"},
    "ALUMINUM": {"title": "Aluminum", "units": "USD/mt", "category": "metals"},
    "IRON_ORE": {"title": "Iron ore", "units": "USD/dmtu", "category": "metals",
                 "aliases": ("Iron ore, cfr spot",)},
    "PALM_OIL": {"title": "Palm oil", "units": "USD/mt", "category": "oils"},
    "RAPESEED_OIL": {"title": "Rapeseed oil", "units": "USD/mt", "category": "oils"},
    "SOYBEAN_OIL": {"title": "Soybean oil", "units": "USD/mt", "category": "oils"},
    "DAP": {"title": "DAP fertilizer", "units": "USD/mt", "category": "fertilizer"},
    "UREA_EE_BULK": {"title": "Urea, E. Europe bulk", "units": "USD/mt", "category": "fertilizer",
                     "aliases": ("Urea",)},
    "TSP": {"title": "TSP fertilizer", "units": "USD/mt", "category": "fertilizer"},
    "POTASSIUM_CHLORIDE": {"title": "Potassium chloride", "units": "USD/mt", "category": "fertilizer"},
}

# The World Bank doc id changes with each Pink Sheet edition; update it (or set
# PINKSHEET_WORKBOOK_URL) when a new edition moves the file. This is the October 2026 edition.
WORKBOOK_DOC_ID = "74e8be41ceb20fa0da750cda2f6b9e4e-0050012026"
DEFAULT_WORKBOOK_URL = (
    f"https://thedocs.worldbank.org/en/doc/{WORKBOOK_DOC_ID}/related/CMO-Historical-Data-Monthly.xlsx"
)
ALLOWED_HOSTS = frozenset({"thedocs.worldbank.org"})


def check_workbook_url(url: str) -> str:
    """Only https URLs on an allowlisted World Bank host; anything else is refused (permanent)."""
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or host not in ALLOWED_HOSTS or parts.username or parts.password:
        raise PermanentError(
            f"Pink Sheet: workbook URL must be https on {', '.join(sorted(ALLOWED_HOSTS))}")
    return url


_WB_PERIOD = re.compile(r"^(\d{4})M(\d{2})$")


def _norm(label: str) -> str:
    """Lowercase, collapse spaces, drop footnote marks so headers match SERIES titles."""
    text = re.sub(r"[*\u00b9\u00b2\u00b3]+", "", str(label or ""))
    return re.sub(r"\s+", " ", text).strip().lower()


# Header label (code or long title, normalized) -> external_id
_HEADER_ALIASES: dict[str, str] = {}
for _code, _info in SERIES.items():
    _HEADER_ALIASES[_norm(_code)] = _code
    _HEADER_ALIASES[_norm(_info["title"])] = _code
    for _alias in _info.get("aliases", ()):
        _HEADER_ALIASES[_norm(_alias)] = _code


def _header_key(label) -> str | None:
    if label is None:
        return None
    raw = str(label).strip()
    return _HEADER_ALIASES.get(_norm(raw)) or _HEADER_ALIASES.get(_norm(raw.replace(" ", "_")))


def _parse_period(raw) -> date | None:
    if raw is None:
        return None
    if isinstance(raw, date):
        return date(raw.year, raw.month, 1)
    text = str(raw).strip()
    if not text:
        return None
    # World Bank style 1960M01
    m = _WB_PERIOD.match(text)
    if m:
        return date(int(m.group(1)), int(m.group(2)), 1)
    # ISO YYYY-MM-DD or YYYY-MM
    if len(text) >= 7 and text[4] == "-":
        try:
            y, m = int(text[:4]), int(text[5:7])
            return date(y, m, 1)
        except ValueError:
            return None
    # Excel serial (days since 1899-12-30); Pink Sheet sometimes stores dates as numbers
    if isinstance(raw, (int, float)) or text.replace(".", "", 1).isdigit():
        try:
            serial = parse_finite(raw, field="period", min=0, max=200000)
        except (TypeError, NotFiniteError):
            return None
        # 1899-12-30 epoch used by Excel
        from datetime import datetime, timedelta
        base = datetime(1899, 12, 30)
        d = (base + timedelta(days=int(serial))).date()
        return date(d.year, d.month, 1)
    return None


def parse_rows(rows: list[list]) -> dict[str, list[Point]]:
    """Parse sheet rows. The header row is the first of the top 15 rows that names at least
    two known commodities (by code or long title); the real workbook has a few title rows
    above it. Dates in column A may be ISO (2023-01-01), World Bank style (1960M01) or an
    Excel serial. Returns {external_id: [Point, ...]} oldest first; unknown columns skipped."""
    header_idx, col_map = None, {}
    for i, row in enumerate(rows[:15]):
        found = {}
        for j, cell in enumerate(row or []):
            if j == 0:
                continue
            key = _header_key(cell)
            if key and key not in found.values():
                found[j] = key
        if len(found) >= 2:
            header_idx, col_map = i, found
            break
    if header_idx is None:
        raise PermanentError("Pink Sheet: no header row with known commodity columns")
    by_id: dict[str, list[Point]] = {k: [] for k in col_map.values()}
    for row in rows[header_idx + 1:]:
        if not row:
            continue
        d = _parse_period(row[0])
        if d is None:
            continue
        for idx, ext_id in col_map.items():
            if idx >= len(row) or row[idx] is None or row[idx] == "":
                continue
            try:
                val = parse_finite(row[idx], field=ext_id)
            except NotFiniteError as err:
                if err.kind == "nonfinite":
                    log.warning("pinksheet: skipped non-finite observation")
                continue   # "..", "n.a.", nan, inf, 1e400 and similar markers
            by_id[ext_id].append(Point(d, val))
    for pts in by_id.values():
        pts.sort(key=lambda p: p.date)
    return {k: v for k, v in by_id.items() if v}


def parse_monthly_workbook(body: bytes, *, sheet_name: str | None = "Monthly Prices") -> dict[str, list[Point]]:
    """Parse the workbook's monthly prices sheet (falls back to the first sheet)."""
    try:
        rows = read_sheet_rows(body, sheet_name=sheet_name)
    except ValueError as exc:
        if "not found" not in str(exc):
            raise
        rows = read_sheet_rows(body)
    if not rows:
        raise PermanentError("Pink Sheet: empty workbook")
    return parse_rows(rows)


@register
class PinkSheetConnector(Connector):
    name = "pinksheet"
    title = "World Bank Pink Sheet"
    description = "Monthly commodity prices (energy, metals, grains, fertilizer) from the World Bank"
    env_key = None   # public workbook; no key
    base_url = "https://thedocs.worldbank.org"
    rate_limit = RateLimit(2, 1)   # one workbook covers every series; stay polite
    # One download serves all series; a small daily cap is enough for schedules.
    daily_budget = 48
    # Workbook changes monthly; cache identical GETs for an hour.
    cache_ttl = 3600
    auth = "none"
    license_note = (
        "World Bank Pink Sheet (https://www.worldbank.org/en/research/commodity-markets). "
        "Open data; cite source and retrieval date."
    )
    lookback_days = 400   # re-read about 13 months of monthly points for revisions
    max_body_bytes = MAX_BODY_BYTES   # about 20 MB; the workbook is a few MB
    allowed_hosts = ALLOWED_HOSTS          # redirects must stay on thedocs.worldbank.org
    default_refresh_seconds = 86400

    def __init__(self, config=None, client=None):
        super().__init__(config=config, client=client)
        self._catalog: dict[str, list[Point]] | None = None

    def workbook_url(self) -> str:
        url = (self.config.get("PINKSHEET_WORKBOOK_URL") or "").strip()
        return check_workbook_url(url or DEFAULT_WORKBOOK_URL)

    def estimate_requests(self, with_metadata: bool) -> int:
        # One workbook download covers metadata and observations for every series.
        return 1

    def _load_catalog(self) -> dict[str, list[Point]]:
        if self._catalog is not None:
            return self._catalog
        url = self.workbook_url()
        resp = self.client.get(url)
        if resp.status == 404:
            raise NotFound("Pink Sheet: workbook not found at configured URL")
        if resp.status != 200 or not resp.body:
            msg = self.redact(f"HTTP {resp.status}")
            raise ConnectorError(f"Pink Sheet download failed: {msg}")
        try:
            self._catalog = parse_monthly_workbook(resp.body)
        except ValueError as exc:
            raise PermanentError(f"Pink Sheet: unreadable workbook ({exc})") from None
        if not self._catalog:
            raise PermanentError("Pink Sheet: workbook parsed but had no series")
        return self._catalog

    def fetch_series(self, external_id: str) -> SeriesMeta:
        ext = (external_id or "").strip().upper()
        info = SERIES.get(ext)
        if info is None:
            raise NotFound(f"Pink Sheet: unknown series id {external_id!r}")
        catalog = self._load_catalog()
        if ext not in catalog:
            raise NotFound(f"Pink Sheet: series {ext!r} missing from workbook")
        pts = catalog[ext]
        meta = {
            "frequency": "Monthly",
            "units": info["units"],
            "category": info["category"],
            "source_url": "https://www.worldbank.org/en/research/commodity-markets",
            "first_date": pts[0].date.isoformat() if pts else None,
            "last_date": pts[-1].date.isoformat() if pts else None,
            "point_count": len(pts),
        }
        return SeriesMeta(external_id=ext, title=info["title"], units=info["units"],
                          frequency="Monthly", metadata=meta)

    def fetch_observations(self, external_id: str, since: date | None = None) -> list[Point]:
        ext = (external_id or "").strip().upper()
        if ext not in SERIES:
            raise NotFound(f"Pink Sheet: unknown series id {external_id!r}")
        catalog = self._load_catalog()
        if ext not in catalog:
            raise NotFound(f"Pink Sheet: series {ext!r} missing from workbook")
        pts = catalog[ext]
        if since is not None:
            pts = [p for p in pts if p.date >= since]
        return list(pts)
