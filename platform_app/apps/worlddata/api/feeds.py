"""/api/v1/feeds: World Data feed CRUD (worlddata:read / worlddata:write)."""
from flask_smorest import Blueprint
from marshmallow import Schema, fields, validate

from platform_app.apps.worlddata.models.feed import FEED_KINDS, Feed
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint(
    "worlddata_feeds_api", __name__, url_prefix="/api/v1/feeds",
    description="World Data feeds (viewer + worlddata:read; member + worlddata:write).",
)


class FeedSchema(Schema):
    id = fields.Integer(dump_only=True)
    workspace_id = fields.Integer(dump_only=True)
    name = fields.String(required=True, validate=validate.Length(min=1, max=200))
    kind = fields.String(load_default="rss", validate=validate.OneOf(FEED_KINDS))
    url = fields.String(required=True, validate=validate.Length(min=1, max=1000))
    enabled = fields.Boolean(load_default=True)
    poll_minutes = fields.Integer(load_default=60, validate=validate.Range(min=1, max=10080))
    last_fetched_at = fields.DateTime(dump_only=True, allow_none=True)
    last_error = fields.String(dump_only=True, allow_none=True)
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True, allow_none=True)


class FeedPatchSchema(FeedSchema):
    """Used with partial=True for updates."""


class FeedQuerySchema(Schema):
    limit = fields.Integer(load_default=50, validate=validate.Range(min=1, max=200))
    offset = fields.Integer(load_default=0, validate=validate.Range(min=0))
    enabled = fields.Boolean(allow_none=True, load_default=None)


def _get_or_404(item_id) -> Feed:
    return Feed.get_scoped_or_404(item_id, f"Feed {item_id} not found")


@blp.get("")
@blp.doc(security=BEARER)
@blp.arguments(FeedQuerySchema, location="query")
@blp.response(200, FeedSchema(many=True))
@requires_role("viewer")
@requires_scope("worlddata:read")
def list_feeds(args):
    stmt = Feed.scoped().order_by(Feed.id.desc()).limit(args["limit"]).offset(args["offset"])
    if args.get("enabled") is not None:
        stmt = stmt.where(Feed.enabled.is_(args["enabled"]))
    return db.session.execute(stmt).scalars().all()


@blp.post("")
@blp.doc(security=BEARER)
@blp.arguments(FeedSchema)
@blp.response(201, FeedSchema)
@requires_role("member")
@requires_scope("worlddata:write")
def create_feed(data):
    if data.get("kind") == "browser_page":
        from flask_smorest import abort
        from platform_app.apps.worlddata.browser import is_allowlisted
        if not is_allowlisted(data.get("url") or ""):
            abort(400, message="browser_page URL is not on the allowlist")
    obj = Feed(**data, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    return obj


@blp.get("/<int:item_id>")
@blp.doc(security=BEARER)
@blp.response(200, FeedSchema)
@requires_role("viewer")
@requires_scope("worlddata:read")
def get_feed(item_id):
    return _get_or_404(item_id)


@blp.route("/<int:item_id>", methods=["PUT", "PATCH"])
@blp.doc(security=BEARER)
@blp.arguments(FeedPatchSchema(partial=True))
@blp.response(200, FeedSchema)
@requires_role("member")
@requires_scope("worlddata:write")
def update_feed(data, item_id):
    obj = _get_or_404(item_id)
    for key, value in data.items():
        setattr(obj, key, value)
    if obj.kind == "browser_page":
        from flask_smorest import abort
        from platform_app.apps.worlddata.browser import is_allowlisted
        if not is_allowlisted(obj.url or ""):
            abort(400, message="browser_page URL is not on the allowlist")
    db.session.commit()
    return obj


@blp.post("/<int:item_id>/poll")
@blp.doc(security=BEARER)
@requires_role("member")
@requires_scope("worlddata:write")
def poll_feed(item_id):
    """Fetch this feed now (fixtures offline when network is off)."""
    from platform_app.apps.worlddata.rss import ingest_feed
    obj = _get_or_404(item_id)
    return ingest_feed(obj, commit=True), 200
