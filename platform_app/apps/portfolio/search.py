"""Search source for the holdings (pf_holdings) (P3.5). See docs/search.md."""
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.core.search import SearchSource

SOURCES = [SearchSource(app="portfolio", label="Holdings", model=Holding,
                        columns=("symbol", "name", "account", "notes"),
                        title="symbol", subtitle="name", endpoint="portfolio.home",
                        scope="holdings:read")]
