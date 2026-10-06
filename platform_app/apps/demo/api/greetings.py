"""Greetings: the example resource. Copy this pattern (or use `flask new-feature`).

Every query goes through Greeting.scoped() / Greeting.get_scoped_or_404(), so rows of other
workspaces are invisible (404) and new rows belong to the current workspace."""
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate

from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import current_user_id, requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.jobs import enqueue
from platform_app.core.workspaces import current_role, current_workspace_id, role_at_least
from platform_app.apps.demo.models import Greeting
from platform_app.apps.demo import export as csv_export

blp = Blueprint("greetings_api", __name__, url_prefix="/api/v1/greetings",
                description="Greetings CRUD in the current workspace (read: public for the default "
                            "workspace, else members; create: viewer+; update: author or member+; "
                            "delete: member+)")


class GreetingSchema(Schema):
    id = fields.Integer(dump_only=True)
    name = fields.String(required=True, validate=validate.Length(min=1, max=60))
    message = fields.String(required=True, validate=validate.Length(min=1, max=280))
    author_id = fields.Integer(dump_only=True, allow_none=True)
    workspace_id = fields.Integer(dump_only=True)
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True, allow_none=True)


class GreetingPatchSchema(GreetingSchema):
    """Same fields as GreetingSchema; used with partial=True for updates."""


class GreetingQuerySchema(Schema):
    q = fields.String(load_default=None, metadata={"description": "Search name/message"})
    limit = fields.Integer(load_default=50, validate=validate.Range(min=1, max=200))
    offset = fields.Integer(load_default=0, validate=validate.Range(min=0))


def _get_or_404(greeting_id) -> Greeting:
    return Greeting.get_scoped_or_404(greeting_id, f"Greeting {greeting_id} not found")


def current_role_at_least(role: str) -> bool:
    return role_at_least(current_role(), role)


def _can_edit(g: Greeting) -> bool:
    uid = current_user_id()  # None for service accounts: bots edit through the member role only
    return current_role_at_least("member") or (uid is not None and g.author_id == uid)


@blp.get("")
@blp.arguments(GreetingQuerySchema, location="query")
@blp.response(200, GreetingSchema(many=True))
@requires_scope("greetings:read")
def list_greetings(args):
    """List greetings, newest first."""
    stmt = Greeting.scoped().order_by(Greeting.id.desc())
    if args["q"]:
        like = f"%{args['q']}%"
        stmt = stmt.where(Greeting.name.ilike(like) | Greeting.message.ilike(like))
    return db.session.execute(stmt.limit(args["limit"]).offset(args["offset"])).scalars().all()


@blp.post("")
@blp.doc(security=BEARER)
@blp.arguments(GreetingSchema)
@blp.response(201, GreetingSchema)
@requires_role("viewer")
@requires_scope("greetings:write")
def create_greeting(data):
    """Create a greeting in the current workspace (any member, viewer or above)."""
    g = Greeting(name=data["name"].strip(), message=data["message"].strip(), author_id=current_user_id(),
                 workspace_id=current_workspace_id())
    db.session.add(g)
    db.session.commit()
    enqueue("greeting_posted", greeting_id=g.id)
    return g


@blp.get("/<int:greeting_id>")
@blp.response(200, GreetingSchema)
@requires_scope("greetings:read")
def get_greeting(greeting_id):
    """Get one greeting."""
    return _get_or_404(greeting_id)


@blp.route("/<int:greeting_id>", methods=["PUT", "PATCH"])
@blp.doc(security=BEARER)
@blp.arguments(GreetingPatchSchema(partial=True))
@blp.response(200, GreetingSchema)
@requires_role("viewer")
@requires_scope("greetings:write")
def update_greeting(data, greeting_id):
    """Update a greeting (its author, or member and above). PATCH/PUT accept partial bodies."""
    g = _get_or_404(greeting_id)
    if not _can_edit(g):
        abort(403, message="Only the author or a member (or higher) can edit this greeting")
    for key, value in data.items():
        setattr(g, key, value.strip() if isinstance(value, str) else value)
    db.session.commit()
    return g


@blp.delete("/<int:greeting_id>")
@blp.doc(security=BEARER)
@blp.response(204)
@requires_role("member")
@requires_scope("greetings:write")
def delete_greeting(greeting_id):
    """Delete a greeting (member and above)."""
    g = _get_or_404(greeting_id)
    db.session.delete(g)
    db.session.commit()


@blp.get("/export")
@blp.doc(security=BEARER, responses={"200": {
    "description": "CSV file (demo-greetings-<YYYY-MM-DD>.csv), header row first",
    "content": {"text/csv": {"schema": {"type": "string"}}}}})
@requires_role("viewer")
@requires_scope("greetings:read")
def export_greetings_csv():
    """Download the greetings of the current workspace as CSV (viewer and above, unlike the
    public list)."""
    return csv_export.csv_response()
