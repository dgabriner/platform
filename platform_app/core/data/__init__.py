"""Shared time-series data layer: series + observations, refreshes through connectors.

    from platform_app.core.data import upsert_observations, refresh_series

See docs/data.md.
"""
from platform_app.core.data.observations import (  # noqa: F401
    delete_series, latest_date, normalize_points, upsert_observations,
)
from platform_app.core.data.fake_seed import ensure_fake_series  # noqa: F401
from platform_app.core.data.summary import latest_value, series_price_summary  # noqa: F401
