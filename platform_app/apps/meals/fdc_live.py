"""Live FoodData Central lookup (C8), off by default.

It runs only when MEALS_FDC_LIVE=1 and FDC_API_KEY holds Danny's own free api.data.gov key
(https://fdc.nal.usda.gov/api-key-signup). Both come from app config or the environment; the
test config never reads them from the environment. With either missing, the lookup refuses
before any request and the app works from FDC JSON files only.

The connector goes through the core connector framework: core `Connector` and `HttpClient`, so
every request takes the shared daily budget and rate limit, the HTTP cache, the raw archive with
the key redacted, the response size cap (max_body_bytes) and the redirect guard (https only, and
never off api.nal.usda.gov). It is not added to the series registry: FDC foods are not time
series, so it does not show up as a series source.
"""
import os

from platform_app.core.connectors.base import Connector, ConnectorError, NotConfigured, NotFound, PermanentError
from platform_app.core.connectors.ratelimit import RateLimit

LIVE_FLAG = "MEALS_FDC_LIVE"
KEY = "FDC_API_KEY"
ALLOWED_HOSTS = frozenset({"api.nal.usda.gov"})


class FdcConnector(Connector):
    name = "fdc"
    title = "USDA FoodData Central"
    description = "Food nutrients from FDC. Foundation, SR Legacy and Survey are per 100 g; branded is per labeled serving."
    env_key = KEY
    base_url = "https://api.nal.usda.gov/fdc/v1"
    auth = "query:api_key"
    # api.data.gov default: 1,000 requests per hour per key (https://api.data.gov/docs/rate-limits/).
    rate_limit = RateLimit(1000, 3600)
    daily_budget = 1000          # well under the vendor limit; a few lookups a week are expected
    cache_ttl = 86400            # foods change rarely; reuse an identical answer for a day
    max_body_bytes = 1024 * 1024  # one food in the full format is about 60 KB
    allowed_hosts = ALLOWED_HOSTS
    license_note = "FoodData Central data are public domain (CC0 1.0): https://fdc.nal.usda.gov/api-guide"

    def fetch_food(self, fdc_id: int) -> dict:
        """One food in FDC's full format. NotFound for an unknown id."""
        self.require_configured()
        url = f"{self.base_url}/food/{int(fdc_id)}"
        params = {"api_key": self.api_key, "format": "full"}
        resp = self.client.get(url, params)
        if resp.status == 404:
            raise NotFound(f"FDC has no food {int(fdc_id)}")
        if resp.status in (401, 403):
            self.client.discard_cached(url, params)
            raise PermanentError(f"FDC refused the key (HTTP {resp.status}); check {KEY}")
        try:
            data = resp.json() if resp.status == 200 else None
        except ValueError:
            data = None
        if not isinstance(data, dict) or "fdcId" not in data:
            self.client.discard_cached(url, params)
            raise ConnectorError(f"FDC answered HTTP {resp.status} without a food")
        return data

    def fetch_series(self, external_id):
        raise PermanentError("FoodData Central is a food lookup, not a series source")

    fetch_observations = fetch_series


def _setting(name):
    """App config wins; outside tests the environment is the fallback."""
    from flask import current_app
    if name in current_app.config:
        return current_app.config[name]
    if current_app.config.get("TESTING"):
        return None
    return os.environ.get(name)


def live_enabled() -> bool:
    raw = _setting(LIVE_FLAG)
    return str(raw or "").strip().lower() in {"1", "true", "yes", "on"}


def connector() -> FdcConnector:
    from flask import current_app
    key = _setting(KEY)
    return FdcConnector({**current_app.config, KEY: key})


def status() -> dict:
    """Safe to show on a page: never the key."""
    conn = connector()
    return {"live": live_enabled(), "configured": conn.is_configured(), "flag": LIVE_FLAG, "env_key": KEY}


def lookup_and_load(fdc_id: int, workspace_id: int) -> dict:
    """Fetch one food live and store it like an imported file (source fdc_live). Raises
    NotConfigured when the live lookup is off, ConnectorError subclasses on fetch failures."""
    if not live_enabled():
        raise NotConfigured(f"Live FDC lookup is off (set {LIVE_FLAG}=1 and {KEY})")
    conn = connector()
    if not conn.is_configured():
        raise NotConfigured(conn.not_configured_message())
    import json

    from platform_app.apps.meals.fdc import load_fdc_json
    record = conn.fetch_food(fdc_id)
    return load_fdc_json(json.dumps(record), workspace_id, source="fdc_live")
