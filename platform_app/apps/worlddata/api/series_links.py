"""/api/v1/series-links: link core Series to a thesis or claim (worlddata scopes)."""
from flask_smorest import Blueprint
from marshmallow import Schema, fields, validate

from platform_app.apps.worlddata.models.claim import Claim
from platform_app.apps.worlddata.models.series_link import SERIES_LINK_ROLES, SeriesLink
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint(
    "worlddata_series_links_api", __name__, url_prefix="/api/v1/series-links",
    description="World Data series links (viewer + worlddata:read; member + worlddata:write).",
)


class SeriesLinkSchema(Schema):
    id = fields.Integer(dump_only=True)
    workspace_id = fields.Integer(dump_only=True)
    thesis_id = fields.Integer(required=True)
    claim_id = fields.Integer(allow_none=True)
    series_id = fields.Integer(required=True)
    role = fields.String(load_default="context", validate=validate.OneOf(SERIES_LINK_ROLES))
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True, allow_none=True)


class SeriesLinkPatchSchema(SeriesLinkSchema):
    """Used with partial=True for updates."""


class SeriesLinkQuerySchema(Schema):
    limit = fields.Integer(load_default=50, validate=validate.Range(min=1, max=200))
    offset = fields.Integer(load_default=0, validate=validate.Range(min=0))
    thesis_id = fields.Integer(allow_none=True, load_default=None)


def _get_or_404(item_id) -> SeriesLink:
    return SeriesLink.get_scoped_or_404(item_id, f"Series link {item_id} not found")


def _validate_refs(data, *, thesis_id=None):
    from platform_app.core.models import Series
    tid = data.get("thesis_id", thesis_id)
    if tid is not None:
        Thesis.get_scoped_or_404(tid, f"Thesis {tid} not found")
    sid = data.get("series_id")
    if sid is not None and db.session.get(Series, sid) is None:
        from flask_smorest import abort
        abort(422, message="series not found")
    cid = data.get("claim_id")
    if cid is not None:
        claim = Claim.get_scoped_or_404(cid, f"Claim {cid} not found")
        if tid is not None and claim.thesis_id != tid:
            from flask_smorest import abort
            abort(422, message="claim does not belong to thesis")


@blp.get("")
@blp.doc(security=BEARER)
@blp.arguments(SeriesLinkQuerySchema, location="query")
@blp.response(200, SeriesLinkSchema(many=True))
@requires_role("viewer")
@requires_scope("worlddata:read")
def list_series_links(args):
    stmt = SeriesLink.scoped().order_by(SeriesLink.id.desc()).limit(args["limit"]).offset(args["offset"])
    if args.get("thesis_id") is not None:
        stmt = stmt.where(SeriesLink.thesis_id == args["thesis_id"])
    return db.session.execute(stmt).scalars().all()


@blp.post("")
@blp.doc(security=BEARER)
@blp.arguments(SeriesLinkSchema)
@blp.response(201, SeriesLinkSchema)
@requires_role("member")
@requires_scope("worlddata:write")
def create_series_link(data):
    _validate_refs(data)
    obj = SeriesLink(**data, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    return obj


@blp.get("/<int:item_id>")
@blp.doc(security=BEARER)
@blp.response(200, SeriesLinkSchema)
@requires_role("viewer")
@requires_scope("worlddata:read")
def get_series_link(item_id):
    return _get_or_404(item_id)


@blp.route("/<int:item_id>", methods=["PUT", "PATCH"])
@blp.doc(security=BEARER)
@blp.arguments(SeriesLinkPatchSchema(partial=True))
@blp.response(200, SeriesLinkSchema)
@requires_role("member")
@requires_scope("worlddata:write")
def update_series_link(data, item_id):
    obj = _get_or_404(item_id)
    merged = {"thesis_id": data.get("thesis_id", obj.thesis_id),
              "series_id": data.get("series_id", obj.series_id),
              "claim_id": data.get("claim_id", obj.claim_id)}
    _validate_refs(merged)
    for key, value in data.items():
        setattr(obj, key, value)
    db.session.commit()
    return obj


@blp.delete("/<int:item_id>")
@blp.doc(security=BEARER)
@blp.response(204)
@requires_role("admin")
@requires_scope("worlddata:write")
def delete_series_link(item_id):
    obj = _get_or_404(item_id)
    db.session.delete(obj)
    db.session.commit()
    return ""
