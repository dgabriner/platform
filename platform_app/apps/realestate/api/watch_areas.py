"""/api/v1/watch-areas: watch areas of the current workspace (C7). Uses the property token
scopes (properties:read, properties:write): areas are part of the property watch."""
from flask import abort
from flask_smorest import Blueprint
from marshmallow import Schema, fields, validate

from platform_app.apps.realestate.geo import properties_in_area
from platform_app.apps.realestate.models.watch_area import MAX_RADIUS_MILES, WatchArea, check_area
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint("watch_areas_api", __name__, url_prefix="/api/v1/watch-areas",
                description="Real Estate watch areas (read: viewer, write: member, delete: admin; "
                            "token scopes: properties:read, properties:write)")


class ReWatchAreaSchema(Schema):
    id = fields.Integer(dump_only=True)
    workspace_id = fields.Integer(dump_only=True)
    name = fields.String(required=True, validate=validate.Length(min=1, max=200))
    center_lat = fields.Float(required=True, validate=validate.Range(min=-90, max=90))
    center_lon = fields.Float(required=True, validate=validate.Range(min=-180, max=180))
    radius_miles = fields.Float(required=True, validate=validate.Range(min=0, max=MAX_RADIUS_MILES,
                                                                       min_inclusive=False))
    max_price = fields.Float(allow_none=True, validate=validate.Range(min=0))
    min_acreage = fields.Float(allow_none=True, validate=validate.Range(min=0))
    max_price_per_acre = fields.Float(allow_none=True, validate=validate.Range(min=0))
    enabled = fields.Boolean(load_default=True)
    notes = fields.String(allow_none=True)
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True, allow_none=True)


class ReWatchAreaPatchSchema(ReWatchAreaSchema):
    """Used with partial=True for updates."""


class ReAreaMatchSchema(Schema):
    property_id = fields.Integer()
    name = fields.String()
    distance_miles = fields.Float()
    price = fields.Float(allow_none=True)
    acreage = fields.Float(allow_none=True)
    price_per_acre = fields.Float(allow_none=True)
    status = fields.String()
    listing_status = fields.String(allow_none=True)


def _get_or_404(area_id) -> WatchArea:
    return WatchArea.get_scoped_or_404(area_id, f"Watch area {area_id} not found")


def _check(obj):
    try:
        check_area(obj.center_lat, obj.center_lon, obj.radius_miles, obj.max_price,
                   obj.min_acreage, obj.max_price_per_acre)
    except (TypeError, ValueError) as exc:
        db.session.rollback()
        abort(422, description=str(exc))


@blp.get("")
@blp.doc(security=BEARER)
@blp.response(200, ReWatchAreaSchema(many=True))
@requires_role("viewer")
@requires_scope("properties:read")
def list_areas():
    """Watch areas of the current workspace, by name."""
    return db.session.execute(WatchArea.scoped().order_by(WatchArea.name, WatchArea.id).limit(200)).scalars().all()


@blp.post("")
@blp.doc(security=BEARER)
@blp.arguments(ReWatchAreaSchema)
@blp.response(201, ReWatchAreaSchema)
@requires_role("member")
@requires_scope("properties:write")
def create_area(data):
    """Create a watch area (member and above). Only properties that start to match it from now
    on alert; existing matches do not."""
    obj = WatchArea(**data, workspace_id=current_workspace_id())
    _check(obj)
    db.session.add(obj)
    db.session.commit()
    return obj


@blp.get("/<int:area_id>")
@blp.doc(security=BEARER)
@blp.response(200, ReWatchAreaSchema)
@requires_role("viewer")
@requires_scope("properties:read")
def get_area(area_id):
    return _get_or_404(area_id)


@blp.route("/<int:area_id>", methods=["PUT", "PATCH"])
@blp.doc(security=BEARER)
@blp.arguments(ReWatchAreaPatchSchema(partial=True))
@blp.response(200, ReWatchAreaSchema)
@requires_role("member")
@requires_scope("properties:write")
def update_area(data, area_id):
    obj = _get_or_404(area_id)
    for k, v in data.items():
        setattr(obj, k, v)
    _check(obj)
    db.session.commit()
    return obj


@blp.delete("/<int:area_id>")
@blp.doc(security=BEARER)
@blp.response(204)
@requires_role("admin")
@requires_scope("properties:write")
def delete_area(area_id):
    obj = _get_or_404(area_id)
    db.session.delete(obj)
    db.session.commit()


@blp.get("/<int:area_id>/matches")
@blp.doc(security=BEARER)
@blp.response(200, ReAreaMatchSchema(many=True))
@requires_role("viewer")
@requires_scope("properties:read")
def area_matches(area_id):
    """Properties inside the area and its limits, nearest first (haversine miles)."""
    area = _get_or_404(area_id)
    return [{"property_id": p.id, "name": p.name, "distance_miles": round(d, 2), "price": p.price,
             "acreage": p.acreage, "price_per_acre": p.price_per_acre, "status": p.status,
             "listing_status": p.listing_status} for p, d in properties_in_area(area)]
