"""Search source for the property shortlist (re_properties) (P3.5). See docs/search.md."""
from platform_app.apps.realestate.models.property import Property
from platform_app.core.search import SearchSource

SOURCES = [SearchSource(app="realestate", label="Properties", model=Property,
                        columns=("name", "address", "county", "state", "notes"),
                        title="name", subtitle="address", endpoint="realestate.home",
                        scope="properties:read")]
