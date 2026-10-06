"""CSV export of the holdings (pf_holdings).
One fixed column list (P3.3), shared by the page and the API.
No workspace ids or other internal columns. See docs/export.md."""
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.core.export import export_csv

TABLE = "holdings"
COLUMNS = (
    "id", "symbol", "name", "account", "quantity", "cost_basis", "series_id", "target_weight",
    "notes", "created_at", "updated_at",
)


def csv_response():
    """Every holding row of the current workspace as portfolio-holdings-<date>.csv."""
    return export_csv(Holding, COLUMNS, app="portfolio", table=TABLE)
