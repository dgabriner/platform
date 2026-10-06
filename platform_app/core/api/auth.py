from flask_login import current_user
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate

from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import login_required, roles_required
from platform_app.core.extensions import db
from platform_app.core.models import User

blp = Blueprint("auth_api", __name__, url_prefix="/api/v1", description="Authentication & users")


class TokenRequestSchema(Schema):
    email = fields.Email(required=True)
    password = fields.String(required=True, load_only=True, validate=validate.Length(min=1))


class TokenSchema(Schema):
    token = fields.String()
    token_type = fields.String()


class UserSchema(Schema):
    id = fields.Integer(dump_only=True)
    email = fields.Email()
    name = fields.String()
    role = fields.String()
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


@blp.get("/auth/me")
@blp.doc(security=BEARER)
@blp.response(200, UserSchema)
@login_required
def me():
    """The currently authenticated user."""
    return current_user


@blp.get("/users")
@blp.doc(security=BEARER)
@blp.response(200, UserSchema(many=True))
@roles_required("owner")
def list_users():
    """List users (owner only)."""
    return db.session.execute(db.select(User).order_by(User.id)).scalars().all()
