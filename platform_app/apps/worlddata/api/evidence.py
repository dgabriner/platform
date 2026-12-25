"""/api/v1/evidence: evidence notes on a thesis (worlddata scopes)."""
from flask_smorest import Blueprint
from marshmallow import Schema, fields, validate

from platform_app.apps.worlddata.models.claim import Claim
from platform_app.apps.worlddata.models.evidence import (
    CREDIBILITY_LEVELS, EPISTEMIC_KINDS, EVIDENCE_SOURCE_TYPES, EVIDENCE_STANCES,
    REVIEW_STATUSES, Evidence,
)
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import current_user_id, requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint(
    "worlddata_evidence_api", __name__, url_prefix="/api/v1/evidence",
    description="World Data evidence notes (viewer + worlddata:read; member + worlddata:write).",
)


class EvidenceSchema(Schema):
    id = fields.Integer(dump_only=True)
    workspace_id = fields.Integer(dump_only=True)
    thesis_id = fields.Integer(required=True)
    claim_id = fields.Integer(allow_none=True)
    source_type = fields.String(load_default="manual", validate=validate.OneOf(EVIDENCE_SOURCE_TYPES))
    title = fields.String(required=True, validate=validate.Length(min=1, max=300))
    body = fields.String(allow_none=True)
    url = fields.String(allow_none=True, validate=validate.Length(max=1000))
    stance = fields.String(load_default="neutral", validate=validate.OneOf(EVIDENCE_STANCES))
    observed_at = fields.DateTime(allow_none=True)
    published_at = fields.DateTime(allow_none=True)
    source_name = fields.String(allow_none=True, validate=validate.Length(max=200))
    epistemic_kind = fields.String(load_default="interpretation", validate=validate.OneOf(EPISTEMIC_KINDS))
    credibility = fields.String(load_default="unknown", validate=validate.OneOf(CREDIBILITY_LEVELS))
    review_status = fields.String(load_default="accepted", validate=validate.OneOf(REVIEW_STATUSES))
    review_note = fields.String(allow_none=True)
    created_by = fields.Integer(dump_only=True, allow_none=True)
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True, allow_none=True)


class EvidencePatchSchema(EvidenceSchema):
    """Used with partial=True for updates."""


class EvidenceQuerySchema(Schema):
    limit = fields.Integer(load_default=50, validate=validate.Range(min=1, max=200))
    offset = fields.Integer(load_default=0, validate=validate.Range(min=0))
    thesis_id = fields.Integer(allow_none=True, load_default=None)


def _get_or_404(item_id) -> Evidence:
    return Evidence.get_scoped_or_404(item_id, f"Evidence {item_id} not found")


def _validate_refs(data, *, thesis_id=None):
    tid = data.get("thesis_id", thesis_id)
    if tid is not None:
        Thesis.get_scoped_or_404(tid, f"Thesis {tid} not found")
    cid = data.get("claim_id")
    if cid is not None:
        claim = Claim.get_scoped_or_404(cid, f"Claim {cid} not found")
        if tid is not None and claim.thesis_id != tid:
            from flask_smorest import abort
            abort(422, message="claim does not belong to thesis")


@blp.get("")
@blp.doc(security=BEARER)
@blp.arguments(EvidenceQuerySchema, location="query")
@blp.response(200, EvidenceSchema(many=True))
@requires_role("viewer")
@requires_scope("worlddata:read")
def list_evidence(args):
    stmt = Evidence.scoped().order_by(Evidence.id.desc()).limit(args["limit"]).offset(args["offset"])
    if args.get("thesis_id") is not None:
        stmt = stmt.where(Evidence.thesis_id == args["thesis_id"])
    return db.session.execute(stmt).scalars().all()


@blp.post("")
@blp.doc(security=BEARER)
@blp.arguments(EvidenceSchema)
@blp.response(201, EvidenceSchema)
@requires_role("member")
@requires_scope("worlddata:write")
def create_evidence(data):
    _validate_refs(data)
    obj = Evidence(**data, workspace_id=current_workspace_id(), created_by=current_user_id())
    db.session.add(obj)
    db.session.commit()
    return obj


@blp.get("/<int:item_id>")
@blp.doc(security=BEARER)
@blp.response(200, EvidenceSchema)
@requires_role("viewer")
@requires_scope("worlddata:read")
def get_evidence(item_id):
    return _get_or_404(item_id)


@blp.route("/<int:item_id>", methods=["PUT", "PATCH"])
@blp.doc(security=BEARER)
@blp.arguments(EvidencePatchSchema(partial=True))
@blp.response(200, EvidenceSchema)
@requires_role("member")
@requires_scope("worlddata:write")
def update_evidence(data, item_id):
    obj = _get_or_404(item_id)
    merged = {"thesis_id": data.get("thesis_id", obj.thesis_id),
              "claim_id": data.get("claim_id", obj.claim_id)}
    _validate_refs(merged)
    for key, value in data.items():
        setattr(obj, key, value)
    db.session.commit()
    return obj
