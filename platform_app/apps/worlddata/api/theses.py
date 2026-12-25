"""/api/v1/theses: thesis CRUD for World Data (scopes worlddata:read / worlddata:write)."""
from flask_smorest import Blueprint
from marshmallow import Schema, fields, validate

from platform_app.apps.worlddata.models.thesis import THESIS_STATUSES, Thesis
from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

blp = Blueprint(
    "worlddata_theses_api", __name__, url_prefix="/api/v1/theses",
    description="World Data theses (read: viewer + worlddata:read; write: member + worlddata:write).",
)


class ThesisSchema(Schema):
    id = fields.Integer(dump_only=True)
    workspace_id = fields.Integer(dump_only=True)
    title = fields.String(required=True, validate=validate.Length(min=1, max=200))
    summary = fields.String(allow_none=True)
    status = fields.String(load_default="active", validate=validate.OneOf(THESIS_STATUSES))
    domain = fields.String(allow_none=True, validate=validate.Length(max=80))
    confidence = fields.Integer(allow_none=True, validate=validate.Range(min=0, max=100))
    next_review_at = fields.Date(allow_none=True)
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True, allow_none=True)


class ThesisPatchSchema(ThesisSchema):
    """Used with partial=True for updates."""


class ThesisQuerySchema(Schema):
    limit = fields.Integer(load_default=50, validate=validate.Range(min=1, max=200))
    offset = fields.Integer(load_default=0, validate=validate.Range(min=0))
    status = fields.String(load_default="", validate=validate.Length(max=40))
    domain = fields.String(load_default="", validate=validate.Length(max=80))


class ClaimBriefSchema(Schema):
    id = fields.Integer()
    text = fields.String()
    kind = fields.String()
    expected_effect = fields.String()
    sort_order = fields.Integer(allow_none=True)


class SeriesLinkBriefSchema(Schema):
    id = fields.Integer()
    series_id = fields.Integer()
    role = fields.String()
    claim_id = fields.Integer(allow_none=True)
    series_key = fields.String(allow_none=True)
    series_title = fields.String(allow_none=True)


class EvidenceBriefSchema(Schema):
    id = fields.Integer()
    title = fields.String()
    stance = fields.String()
    source_type = fields.String()
    claim_id = fields.Integer(allow_none=True)
    observed_at = fields.DateTime(allow_none=True)


class RelatedThesisBriefSchema(Schema):
    id = fields.Integer()
    to_thesis_id = fields.Integer()
    role = fields.String()
    note = fields.String(allow_none=True)
    to_title = fields.String(allow_none=True)
    to_domain = fields.String(allow_none=True)


class ThesisDetailSchema(Schema):
    thesis = fields.Nested(ThesisSchema)
    claims = fields.List(fields.Nested(ClaimBriefSchema))
    falsifiers = fields.List(fields.Nested(ClaimBriefSchema))
    series_links = fields.List(fields.Nested(SeriesLinkBriefSchema))
    evidence = fields.List(fields.Nested(EvidenceBriefSchema))
    related = fields.List(fields.Nested(RelatedThesisBriefSchema))


def _get_or_404(item_id) -> Thesis:
    return Thesis.get_scoped_or_404(item_id, f"Thesis {item_id} not found")


@blp.get("")
@blp.doc(security=BEARER)
@blp.arguments(ThesisQuerySchema, location="query")
@blp.response(200, ThesisSchema(many=True))
@requires_role("viewer")
@requires_scope("worlddata:read")
def list_theses(args):
    stmt = Thesis.scoped().order_by(Thesis.id.desc()).limit(args["limit"]).offset(args["offset"])
    if args.get("status") in THESIS_STATUSES:
        stmt = stmt.where(Thesis.status == args["status"])
    if args.get("domain"):
        stmt = stmt.where(Thesis.domain == args["domain"])
    return db.session.execute(stmt).scalars().all()


@blp.post("")
@blp.doc(security=BEARER)
@blp.arguments(ThesisSchema)
@blp.response(201, ThesisSchema)
@requires_role("member")
@requires_scope("worlddata:write")
def create_thesis(data):
    obj = Thesis(**data, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    return obj


@blp.get("/<int:item_id>")
@blp.doc(security=BEARER)
@blp.response(200, ThesisSchema)
@requires_role("viewer")
@requires_scope("worlddata:read")
def get_thesis(item_id):
    return _get_or_404(item_id)


@blp.get("/<int:item_id>/detail")
@blp.doc(security=BEARER)
@blp.response(200, ThesisDetailSchema)
@requires_role("viewer")
@requires_scope("worlddata:read")
def get_thesis_detail(item_id):
    from platform_app.apps.worlddata.models.claim import Claim
    from platform_app.apps.worlddata.models.evidence import Evidence
    from platform_app.apps.worlddata.models.related_thesis import RelatedThesis
    from platform_app.apps.worlddata.models.series_link import SeriesLink
    obj = _get_or_404(item_id)
    rows = db.session.execute(
        Claim.scoped().where(Claim.thesis_id == obj.id)
        .order_by(Claim.sort_order.is_(None), Claim.sort_order, Claim.id)).scalars().all()
    links = db.session.execute(
        SeriesLink.scoped().where(SeriesLink.thesis_id == obj.id)
        .order_by(SeriesLink.id)).scalars().all()
    evidence = db.session.execute(
        Evidence.scoped().where(Evidence.thesis_id == obj.id)
        .order_by(Evidence.observed_at.is_(None), Evidence.observed_at.desc(), Evidence.id.desc())
    ).scalars().all()
    related_rows = db.session.execute(
        RelatedThesis.scoped().where(RelatedThesis.from_thesis_id == obj.id)
        .order_by(RelatedThesis.id)).scalars().all()
    link_payload = []
    for link in links:
        series = link.series
        link_payload.append({
            "id": link.id, "series_id": link.series_id, "role": link.role,
            "claim_id": link.claim_id,
            "series_key": series.key if series else None,
            "series_title": series.title if series else None,
        })
    related_payload = []
    for edge in related_rows:
        other = edge.to_thesis
        related_payload.append({
            "id": edge.id, "to_thesis_id": edge.to_thesis_id, "role": edge.role,
            "note": edge.note,
            "to_title": other.title if other else None,
            "to_domain": other.domain if other else None,
        })
    return {
        "thesis": obj,
        "claims": [c for c in rows if c.kind == "claim"],
        "falsifiers": [c for c in rows if c.kind == "falsifier"],
        "series_links": link_payload,
        "evidence": evidence,
        "related": related_payload,
    }


@blp.route("/<int:item_id>", methods=["PUT", "PATCH"])
@blp.doc(security=BEARER)
@blp.arguments(ThesisPatchSchema(partial=True))
@blp.response(200, ThesisSchema)
@requires_role("member")
@requires_scope("worlddata:write")
def update_thesis(data, item_id):
    obj = _get_or_404(item_id)
    for key, value in data.items():
        setattr(obj, key, value)
    db.session.commit()
    return obj
