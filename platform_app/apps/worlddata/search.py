"""Search sources for World Data theses, claims, and evidence. See docs/search.md."""
from platform_app.apps.worlddata.models.claim import Claim
from platform_app.apps.worlddata.models.evidence import Evidence
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.core.search import SearchSource

SOURCES = [
    SearchSource(
        app="worlddata", label="Theses", model=Thesis,
        columns=("title", "summary", "status", "domain"),
        title="title", subtitle="domain", endpoint="worlddata.thesis_detail",
        scope="worlddata:read", endpoint_id_arg="item_id"),
    SearchSource(
        app="worlddata", label="Claims", model=Claim,
        columns=("text", "kind", "expected_effect"),
        title="text", subtitle="kind", endpoint="worlddata.thesis_detail",
        scope="worlddata:read", endpoint_id_arg="item_id", endpoint_id_attr="thesis_id"),
    SearchSource(
        app="worlddata", label="Evidence", model=Evidence,
        columns=("title", "body", "stance", "source_type"),
        title="title", subtitle="stance", endpoint="worlddata.thesis_detail",
        scope="worlddata:read", endpoint_id_arg="item_id", endpoint_id_attr="thesis_id"),
]
