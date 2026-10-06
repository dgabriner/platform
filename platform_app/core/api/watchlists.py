"""/api/v1/watchlists: workspace watchlists of (global) series.

Read: viewer + watchlists:read. Create, update, add or remove series: member +
watchlists:write. Delete a watchlist: admin + watchlists:write (same ladder as generated
features). Every row is looked up through the current workspace; other workspaces get 404.
"""
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate
from sqlalchemy.exc import IntegrityError

from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import current_user_id, requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint("watchlists_api", __name__, url_prefix="/api/v1/watchlists",
                description="Workspace watchlists of series (read: viewer, write: member, delete: admin; "
                            "token scopes: watchlists:read, watchlists:write)")


class WatchlistItemSchema(Schema):
    id = fields.Integer(dump_only=True)
    series_id = fields.Integer(required=True)
    series_key = fields.String(dump_only=True, attribute="series.key")
    series_title = fields.String(dump_only=True, attribute="series.title")
    note = fields.String(allow_none=True, validate=validate.Length(max=500))
    created_at = fields.DateTime(dump_only=True)


class WatchlistSchema(Schema):
    id = fields.Integer(dump_only=True)
    workspace_id = fields.Integer(dump_only=True)
    name = fields.String(required=True, validate=validate.Length(min=1, max=120))
    description = fields.String(allow_none=True, validate=validate.Length(max=2000))
    item_count = fields.Function(lambda w: len(w.items), dump_only=True)
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True, allow_none=True)


class WatchlistPatchSchema(WatchlistSchema):
    """Used with partial=True for updates."""


class WatchlistDetailSchema(WatchlistSchema):
    items = fields.List(fields.Nested(WatchlistItemSchema), dump_only=True)


class ListQuerySchema(Schema):
    limit = fields.Integer(load_default=50, validate=validate.Range(min=1, max=200))
    offset = fields.Integer(load_default=0, validate=validate.Range(min=0))


def _get_or_404(watchlist_id):
    from platform_app.core.models import Watchlist
    return Watchlist.get_scoped_or_404(watchlist_id, f"Watchlist {watchlist_id} not found")


def _commit_or_409(message):
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(409, message=message)


@blp.get("")
@blp.doc(security=BEARER)
@blp.arguments(ListQuerySchema, location="query")
@blp.response(200, WatchlistSchema(many=True))
@requires_role("viewer")
@requires_scope("watchlists:read")
def list_watchlists(args):
    """Watchlists of the current workspace, by name."""
    from platform_app.core.models import Watchlist
    stmt = Watchlist.scoped().order_by(Watchlist.name).limit(args["limit"]).offset(args["offset"])
    return db.session.execute(stmt).scalars().all()


@blp.post("")
@blp.doc(security=BEARER)
@blp.arguments(WatchlistSchema)
@blp.response(201, WatchlistDetailSchema)
@requires_role("member")
@requires_scope("watchlists:write")
def create_watchlist(data):
    """Create a watchlist in the current workspace (member and above)."""
    from platform_app.core.models import Watchlist
    wl = Watchlist(workspace_id=current_workspace_id(), created_by_id=current_user_id(), **data)
    db.session.add(wl)
    _commit_or_409(f"A watchlist named {data['name']!r} already exists in this workspace")
    return wl


@blp.get("/<int:watchlist_id>")
@blp.doc(security=BEARER)
@blp.response(200, WatchlistDetailSchema)
@requires_role("viewer")
@requires_scope("watchlists:read")
def get_watchlist(watchlist_id):
    """One watchlist with its series."""
    return _get_or_404(watchlist_id)


@blp.route("/<int:watchlist_id>", methods=["PUT", "PATCH"])
@blp.doc(security=BEARER)
@blp.arguments(WatchlistPatchSchema(partial=True))
@blp.response(200, WatchlistDetailSchema)
@requires_role("member")
@requires_scope("watchlists:write")
def update_watchlist(data, watchlist_id):
    """Rename or describe a watchlist (member and above)."""
    wl = _get_or_404(watchlist_id)
    for k, v in data.items():
        setattr(wl, k, v)
    _commit_or_409("Another watchlist in this workspace has that name")
    return wl


@blp.delete("/<int:watchlist_id>")
@blp.doc(security=BEARER)
@blp.response(204)
@requires_role("admin")
@requires_scope("watchlists:write")
def delete_watchlist(watchlist_id):
    """Delete a watchlist and its items (admin and above)."""
    db.session.delete(_get_or_404(watchlist_id))
    db.session.commit()


@blp.post("/<int:watchlist_id>/items")
@blp.doc(security=BEARER)
@blp.arguments(WatchlistItemSchema)
@blp.response(201, WatchlistItemSchema)
@requires_role("member")
@requires_scope("watchlists:write")
def add_item(data, watchlist_id):
    """Add a series to a watchlist (member and above). 409 if it is already there."""
    from platform_app.core.models import Series, WatchlistItem
    wl = _get_or_404(watchlist_id)
    if db.session.get(Series, data["series_id"]) is None:
        abort(422, errors={"json": {"series_id": [f"Series {data['series_id']} not found"]}})
    it = WatchlistItem(workspace_id=wl.workspace_id, watchlist_id=wl.id, **data)
    db.session.add(it)
    _commit_or_409(f"Series {data['series_id']} is already on this watchlist")
    return it


@blp.delete("/<int:watchlist_id>/items/<int:series_id>")
@blp.doc(security=BEARER)
@blp.response(204)
@requires_role("member")
@requires_scope("watchlists:write")
def remove_item(watchlist_id, series_id):
    """Remove a series from a watchlist (member and above)."""
    from platform_app.core.models import WatchlistItem
    wl = _get_or_404(watchlist_id)
    it = db.session.execute(WatchlistItem.scoped().filter_by(watchlist_id=wl.id, series_id=series_id)).scalar()
    if it is None:
        abort(404, message=f"Series {series_id} is not on watchlist {watchlist_id}")
    db.session.delete(it)
    db.session.commit()
