"""CSV export of the products (products).
One fixed column list (P3.3), shared by the page and the API.
No workspace ids or other internal columns. See docs/export.md."""
from platform_app.apps.demo.models.product import Product
from platform_app.core.export import export_csv

TABLE = "products"
COLUMNS = (
    "id", "name", "description", "price", "in_stock", "created_at", "updated_at",
)


def csv_response():
    """Every product row of the current workspace as demo-products-<date>.csv."""
    return export_csv(Product, COLUMNS, app="demo", table=TABLE)
