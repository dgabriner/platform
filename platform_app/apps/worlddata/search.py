"""Search sources for World Data theses, claims, evidence, series links, and news."""
from platform_app.apps.worlddata.models.claim import Claim
from platform_app.apps.worlddata.models.evidence import Evidence
from platform_app.apps.worlddata.models.news_item import NewsItem
from platform_app.apps.worlddata.models.series_link import SeriesLink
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
    SearchSource(
        app="worlddata", label="Series", model=SeriesLink,
        columns=("role",), title="title", subtitle="source",
        title_on_join=True, subtitle_on_join=True,
        join_fk="series_id", join_relation="series",
        join_columns=("title", "external_id", "source"),
        endpoint="worlddata.thesis_detail", scope="worlddata:read",
        endpoint_id_arg="item_id", endpoint_id_attr="thesis_id"),
    SearchSource(
        app="worlddata", label="News", model=NewsItem,
        columns=("title", "summary"),
        title="title", subtitle="summary", endpoint="worlddata.news_inbox",
        scope="worlddata:read", anchor_attr="id", anchor_prefix="news-"),
]
