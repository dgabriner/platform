"""CSV export of the property shortlist (re_properties).
One fixed column list (P3.3), shared by the page and the API.
No workspace ids or other internal columns. See docs/export.md."""
from platform_app.apps.realestate.models.property import Property
from platform_app.core.export import export_csv

TABLE = "properties"
COLUMNS = (
    "id", "name", "status", "address", "county", "state", "price", "acreage", "drive_minutes", "latitude",
    "longitude", "listing_url", "down_payment_pct", "loan_rate_pct", "loan_term_years",
    "notes", "created_at", "updated_at",
)


def csv_response():
    """Every property row of the current workspace as realestate-properties-<date>.csv."""
    return export_csv(Property, COLUMNS, app="realestate", table=TABLE)
