"""/api/v1/claims: claim CRUD under a thesis (scopes worlddata:read / worlddata:write)."""
from flask_smorest import Blueprint
from marshmallow import Schema, fields, validate

from platform_app.apps.worlddata.models.claim import CLAIM_EFFECTS, CLAIM_KINDS, Claim
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint(
    "worlddata_claims_api", __name__, url_prefix="/api/v1/claims",
    description="World Data claims and falsifiers (viewer + worlddata:read; member + worlddata:write).",
)


class ClaimSchema(Schema):
    id = fields.Integer(dump_only=True)
    workspace_id = fields.Integer(dump_only=True)
    thesis_id = fields.Integer(required=True)
    text = fields.String(required=True, validate=validate.Length(min=1, max=5000))
    kind = fields.String(load_default="claim", validate=validate.OneOf(CLAIM_KINDS))
    expected_effect = fields.String(load_default="watch", validate=validate.OneOf(CLAIM_EFFECTS))
    sort_order = fields.Integer(allow_none=True)
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True, allow_none=True)


class ClaimPatchSchema(ClaimSchema):
    """Used with partial=True for updates."""


class ClaimQuerySchema(Schema):
    limit = fields.Integer(load_default=50, validate=validate.Range(min=1, max=200))
    offset = fields.Integer(load_default=0, validate=validate.Range(min=0))
    thesis_id = fields.Integer(allow_none=True, load_default=None)


def _get_or_404(item_id) -> Claim:
    return Claim.get_scoped_or_404(item_id, f"Claim {item_id} not found")


@blp.get("")
@blp.doc(security=BEARER)
@blp.arguments(ClaimQuerySchema, location="query")
@blp.response(200, ClaimSchema(many=True))
@requires_role("viewer")
@requires_scope("worlddata:read")
def list_claims(args):
    stmt = Claim.scoped().order_by(Claim.id.desc()).limit(args["limit"]).offset(args["offset"])
    if args.get("thesis_id") is not None:
        stmt = stmt.where(Claim.thesis_id == args["thesis_id"])
    return db.session.execute(stmt).scalars().all()


@blp.post("")
@blp.doc(security=BEARER)
@blp.arguments(ClaimSchema)
@blp.response(201, ClaimSchema)
@requires_role("member")
@requires_scope("worlddata:write")
def create_claim(data):
    Thesis.get_scoped_or_404(data["thesis_id"], f"Thesis {data['thesis_id']} not found")
    obj = Claim(**data, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    return obj


@blp.get("/<int:item_id>")
@blp.doc(security=BEARER)
@blp.response(200, ClaimSchema)
@requires_role("viewer")
@requires_scope("worlddata:read")
def get_claim(item_id):
    return _get_or_404(item_id)


@blp.route("/<int:item_id>", methods=["PUT", "PATCH"])
@blp.doc(security=BEARER)
@blp.arguments(ClaimPatchSchema(partial=True))
@blp.response(200, ClaimSchema)
@requires_role("member")
@requires_scope("worlddata:write")
def update_claim(data, item_id):
    obj = _get_or_404(item_id)
    if "thesis_id" in data:
        Thesis.get_scoped_or_404(data["thesis_id"], f"Thesis {data['thesis_id']} not found")
    for key, value in data.items():
        setattr(obj, key, value)
    db.session.commit()
    return obj
