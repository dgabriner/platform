"""Greetings — the example resource. Copy this pattern (or use `flask new-feature`)."""
from flask_login import current_user
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate

from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import login_required, roles_required
from platform_app.core.extensions import db
from platform_app.core.jobs import enqueue
from platform_app.apps.demo.models import Greeting

blp = Blueprint("greetings_api", __name__, url_prefix="/api/v1/greetings",
                description="Greetings CRUD (read: public, create: any signed-in user, "
                            "update: author/staff/owner, delete: staff/owner)")


class GreetingSchema(Schema):
    id = fields.Integer(dump_only=True)
    name = fields.String(required=True, validate=validate.Length(min=1, max=60))
    message = fields.String(required=True, validate=validate.Length(min=1, max=280))
    author_id = fields.Integer(dump_only=True, allow_none=True)
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True, allow_none=True)


class GreetingPatchSchema(GreetingSchema):
    """Same fields as GreetingSchema; used with partial=True for updates."""


class GreetingQuerySchema(Schema):
    q = fields.String(load_default=None, metadata={"description": "Search name/message"})
    limit = fields.Integer(load_default=50, validate=validate.Range(min=1, max=200))
    offset = fields.Integer(load_default=0, validate=validate.Range(min=0))


def _get_or_404(greeting_id) -> Greeting:
    g = db.session.get(Greeting, greeting_id)
    if g is None:
        abort(404, message=f"Greeting {greeting_id} not found")
    return g


def _can_edit(g: Greeting) -> bool:
    return current_user.has_role("owner", "staff") or g.author_id == current_user.id


@blp.get("")
@blp.arguments(GreetingQuerySchema, location="query")
@blp.response(200, GreetingSchema(many=True))
def list_greetings(args):
    """List greetings, newest first."""
    stmt = db.select(Greeting).order_by(Greeting.id.desc())
    if args["q"]:
        like = f"%{args['q']}%"
        stmt = stmt.where(Greeting.name.ilike(like) | Greeting.message.ilike(like))
    return db.session.execute(stmt.limit(args["limit"]).offset(args["offset"])).scalars().all()


@blp.post("")
@blp.doc(security=BEARER)
@blp.arguments(GreetingSchema)
@blp.response(201, GreetingSchema)
@login_required
def create_greeting(data):
    """Create a greeting (signed-in users)."""
    g = Greeting(name=data["name"].strip(), message=data["message"].strip(), author_id=current_user.id)
    db.session.add(g)
    db.session.commit()
    enqueue("greeting_posted", greeting_id=g.id)
    return g


@blp.get("/<int:greeting_id>")
@blp.response(200, GreetingSchema)
def get_greeting(greeting_id):
    """Get one greeting."""
    return _get_or_404(greeting_id)


@blp.route("/<int:greeting_id>", methods=["PUT", "PATCH"])
@blp.doc(security=BEARER)
@blp.arguments(GreetingPatchSchema(partial=True))
@blp.response(200, GreetingSchema)
@login_required
def update_greeting(data, greeting_id):
    """Update a greeting (author, staff or owner). PATCH/PUT accept partial bodies."""
    g = _get_or_404(greeting_id)
    if not _can_edit(g):
        abort(403, message="Only the author, staff or owner can edit this greeting")
    for key, value in data.items():
        setattr(g, key, value.strip() if isinstance(value, str) else value)
    db.session.commit()
    return g


@blp.delete("/<int:greeting_id>")
@blp.doc(security=BEARER)
@blp.response(204)
@roles_required("owner", "staff")
def delete_greeting(greeting_id):
    """Delete a greeting (staff or owner)."""
    g = _get_or_404(greeting_id)
    db.session.delete(g)
    db.session.commit()
