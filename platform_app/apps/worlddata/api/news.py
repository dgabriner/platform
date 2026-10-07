"""/api/v1/news-items: World Data news items (worlddata:read / worlddata:write)."""
from flask_smorest import Blueprint
from marshmallow import Schema, fields, validate

from platform_app.apps.worlddata.models.feed import Feed
from platform_app.apps.worlddata.models.news_item import NewsItem
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint(
    "worlddata_news_api", __name__, url_prefix="/api/v1/news-items",
    description="World Data news items (viewer + worlddata:read; member + worlddata:write).",
)


class NewsItemSchema(Schema):
    id = fields.Integer(dump_only=True)
    workspace_id = fields.Integer(dump_only=True)
    feed_id = fields.Integer(required=True)
    title = fields.String(required=True, validate=validate.Length(min=1, max=500))
    url = fields.String(allow_none=True, validate=validate.Length(max=1000))
    summary = fields.String(allow_none=True)
    published_at = fields.DateTime(allow_none=True)
    fetched_at = fields.DateTime(dump_only=True)
    fingerprint = fields.String(dump_only=True)
    raw_archive_id = fields.Integer(allow_none=True, dump_only=True)
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True, allow_none=True)


class NewsItemQuerySchema(Schema):
    limit = fields.Integer(load_default=50, validate=validate.Range(min=1, max=200))
    offset = fields.Integer(load_default=0, validate=validate.Range(min=0))
    feed_id = fields.Integer(allow_none=True, load_default=None)


def _get_or_404(item_id) -> NewsItem:
    return NewsItem.get_scoped_or_404(item_id, f"News item {item_id} not found")


@blp.get("")
@blp.doc(security=BEARER)
@blp.arguments(NewsItemQuerySchema, location="query")
@blp.response(200, NewsItemSchema(many=True))
@requires_role("viewer")
@requires_scope("worlddata:read")
def list_news_items(args):
    stmt = NewsItem.scoped().order_by(
        NewsItem.published_at.is_(None), NewsItem.published_at.desc(), NewsItem.id.desc()
    ).limit(args["limit"]).offset(args["offset"])
    if args.get("feed_id") is not None:
        stmt = stmt.where(NewsItem.feed_id == args["feed_id"])
    return db.session.execute(stmt).scalars().all()


@blp.post("")
@blp.doc(security=BEARER)
@blp.arguments(NewsItemSchema)
@blp.response(201, NewsItemSchema)
@requires_role("member")
@requires_scope("worlddata:write")
def create_news_item(data):
    """Manual news item (fingerprint from feed + url/title). Prefer poll for RSS."""
    from platform_app.apps.worlddata.rss import fingerprint_for
    from platform_app.core.utils import utcnow
    Feed.get_scoped_or_404(data["feed_id"], f"Feed {data['feed_id']} not found")
    fp = fingerprint_for(data["feed_id"], guid=None, link=data.get("url"), title=data["title"])
    obj = NewsItem(
        **{k: v for k, v in data.items() if k != "fingerprint"},
        fingerprint=fp, fetched_at=utcnow(), workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    return obj


@blp.get("/<int:item_id>")
@blp.doc(security=BEARER)
@blp.response(200, NewsItemSchema)
@requires_role("viewer")
@requires_scope("worlddata:read")
def get_news_item(item_id):
    return _get_or_404(item_id)
