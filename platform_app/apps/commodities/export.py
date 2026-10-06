"""CSV export of the commodity watchlist (cmd_commodities).
One fixed column list (P3.3), shared by the page and the API.
No workspace ids or other internal columns. See docs/export.md."""
from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.core.export import export_csv

TABLE = "commodities"
COLUMNS = (
    "id", "name", "category", "unit", "series_source", "series_key", "series_id", "watching",
    "alert_above", "alert_below", "notes", "created_at", "updated_at",
)


def csv_response():
    """Every commodity row of the current workspace as commodities-commodities-<date>.csv."""
    return export_csv(Commodity, COLUMNS, app="commodities", table=TABLE)
