"""CSV export of the greetings (greetings), the table on the demo home page.
One fixed column list (P3.3), shared by the page and the API.
No workspace ids or other internal columns. See docs/export.md.

The generated products files stay byte for byte what `flask new-feature` writes
(tests/test_generator.py), so demo exports greetings instead."""
from platform_app.apps.demo.models.greeting import Greeting
from platform_app.core.export import export_csv

TABLE = "greetings"
COLUMNS = ("id", "name", "message", "author_id", "created_at", "updated_at")


def csv_response():
    """Every greeting of the current workspace as demo-greetings-<date>.csv."""
    return export_csv(Greeting, COLUMNS, app="demo", table=TABLE)
