from flask_login import current_user
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate

from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import login_required, requires_role
from platform_app.core.extensions import db
from platform_app.core.models import Membership, User
from platform_app.core import workspaces as ws

blp = Blueprint("auth_api", __name__, url_prefix="/api/v1", description="Authentication & users")


class TokenRequestSchema(Schema):
    email = fields.Email(required=True)
    password = fields.String(required=True, load_only=True, validate=validate.Length(min=1))


class TokenSchema(Schema):
    token = fields.String()
    token_type = fields.String()


class WorkspaceMembershipSchema(Schema):
    id = fields.Integer(attribute="workspace_id")
    slug = fields.String(attribute="workspace.slug")
    name = fields.String(attribute="workspace.name")
    role = fields.String()


class UserSchema(Schema):
    id = fields.Integer(dump_only=True)
    email = fields.Email()
    name = fields.String()
    role = fields.Function(lambda u: ws.role_of(u, ws.current_workspace_id()), allow_none=True,
                           metadata={"description": "Role in the current workspace"})
    active = fields.Boolean()
    created_at = fields.DateTime()
    last_login_at = fields.DateTime(allow_none=True)


@blp.post("/auth/token")
@blp.arguments(TokenRequestSchema)
@blp.response(201, TokenSchema)
def issue_token(data):
    """Exchange email + password for a Bearer API token (revokes the previous token)."""
    user = db.session.execute(db.select(User).filter_by(email=data["email"].lower())).scalar()
    if not user or not user.is_active or not user.check_password(data["password"]):
        abort(401, message="Invalid email or password")
    token = user.issue_api_token()
    db.session.commit()
    return {"token": token, "token_type": "Bearer"}


class MeSchema(UserSchema):
    workspace = fields.Function(lambda u: getattr(ws.current_workspace(), "slug", None), allow_none=True,
                                metadata={"description": "Current workspace (X-Workspace header, else first)"})
    workspaces = fields.Function(lambda u: WorkspaceMembershipSchema(many=True).dump(ws.memberships_of(u)))


@blp.get("/auth/me")
@blp.doc(security=BEARER)
@blp.response(200, MeSchema)
@login_required
def me():
    """The currently authenticated user, the current workspace and all of the user's workspaces."""
    return current_user


@blp.get("/users")
@blp.doc(security=BEARER)
@blp.response(200, UserSchema(many=True))
@requires_role("admin")
def list_users():
    """List the members of the current workspace (admin or owner)."""
    return db.session.execute(
        db.select(User).join(Membership, Membership.user_id == User.id)
        .where(Membership.workspace_id == ws.current_workspace_id()).order_by(User.id)).scalars().all()
