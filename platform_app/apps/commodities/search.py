"""Search source for the commodity watchlist (cmd_commodities) (P3.5). See docs/search.md."""
from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.core.search import SearchSource

SOURCES = [SearchSource(app="commodities", label="Commodities", model=Commodity,
                        columns=("name", "category", "unit", "series_key", "notes"),
                        title="name", subtitle="category", endpoint="commodities.detail",
                        endpoint_id_arg="item_id", scope="commodities:read")]
