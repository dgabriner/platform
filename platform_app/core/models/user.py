import hashlib
import json
import secrets

from flask import current_app
from flask_login import UserMixin
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

# Legacy, pre-workspace roles. Access control now uses workspace memberships
# (platform_app.core.models.workspace); users.role is kept, unread, until a later migration
# drops it, so older code and a downgrade still find a valid value.
ROLES = ("owner", "staff", "driver")  # highest -> lowest privilege (legacy)
DEFAULT_ROLE = "driver"


class User(UserMixin, db.Model):
    __tablename__ = "users"
    is_service_account = False

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), nullable=False, unique=True, index=True)
    name = db.Column(db.String(120), nullable=False, default="")
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default=DEFAULT_ROLE, index=True)  # legacy, unread
    active = db.Column(db.Boolean, nullable=False, default=True)
    api_token_hash = db.Column(db.String(64), nullable=True, unique=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_login_at = db.Column(db.DateTime, nullable=True)
    # Blank timezone means the server DISPLAY_TZ. hidden_apps is a JSON list of app names
    # removed from this user's nav and dashboard (the apps stay enabled for everyone else).
    timezone = db.Column(db.String(64), nullable=True)
    hidden_apps = db.Column(db.Text, nullable=True)
    # Bumped on password change so other sessions fail the stamp in load_user.
    auth_rev = db.Column(db.Integer, nullable=False, default=0, server_default="0")

    # --- passwords -----------------------------------------------------------------------
    def set_password(self, password: str) -> None:
        method = "scrypt:32768:8:1"
        try:
            method = current_app.config.get("PASSWORD_HASH_METHOD", method)
        except RuntimeError:
            pass
        self.password_hash = generate_password_hash(password, method=method)

    def change_password(self, password: str) -> None:
        """Set a new password, sign out other sessions and remember-me cookies, revoke API tokens.

        auth_rev is part of get_id(), so a session or remember cookie minted before the change
        no longer loads. Personal API tokens (scoped rows and the legacy users.api_token_hash)
        are revoked too: a leaked token should not outlive the password it was issued under."""
        self.set_password(password)
        self.auth_rev = int(self.auth_rev or 0) + 1
        self.api_token_hash = None
        if self.id is not None:
            from platform_app.core.models.api_token import ApiToken
            db.session.execute(
                db.update(ApiToken)
                .where(ApiToken.user_id == self.id, ApiToken.revoked_at.is_(None))
                .values(revoked_at=utcnow()))

    def get_id(self) -> str:
        """Session and remember-me id: "<id>:<auth_rev>". A password change makes old ids stale."""
        return f"{self.id}:{int(self.auth_rev or 0)}"

    def check_password(self, password: str) -> bool:
        return bool(self.password_hash) and check_password_hash(self.password_hash, password)

    def hidden_app_set(self) -> set[str]:
        raw = self.hidden_apps or ""
        if not raw.strip():
            return set()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return set()
        if not isinstance(data, list):
            return set()
        return {str(name) for name in data if isinstance(name, str) and name}

    def set_hidden_apps(self, names) -> None:
        clean = sorted({str(name) for name in names if name})
        self.hidden_apps = json.dumps(clean) if clean else None

    # --- roles ----------------------------------------------------------------------------
    @property
    def is_active(self) -> bool:  # flask-login hook
        return bool(self.active)

    def has_role(self, *roles: str) -> bool:
        """At least the lowest of `roles` in the current workspace (legacy names accepted)."""
        from platform_app.core.workspaces import role_at_least, role_of
        mine = role_of(self)
        return bool(roles) and any(role_at_least(mine, r) for r in roles)

    @property
    def workspace_role(self) -> str | None:
        """Role in the current workspace (or the first workspace outside a request)."""
        from platform_app.core.workspaces import role_of
        return role_of(self)

    @property
    def is_owner(self) -> bool:
        return self.has_role("owner")

    @property
    def is_platform_owner(self) -> bool:
        """Owner of the default workspace: may use /admin across all workspaces."""
        from platform_app.core.workspaces import default_workspace, role_of
        ws = default_workspace()
        return ws is not None and role_of(self, ws) == "owner"

    # --- API tokens (only the SHA-256 hash is stored) -------------------------------------
    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def issue_api_token(self) -> str:
        token = "hdb_" + secrets.token_urlsafe(32)
        self.api_token_hash = self.hash_token(token)
        return token

    @classmethod
    def from_api_token(cls, token: str):
        if not token:
            return None
        return db.session.execute(
            db.select(cls).filter_by(api_token_hash=cls.hash_token(token))).scalar()

    # --- password reset tokens (signed, time-limited, single-use) -------------------------
    @staticmethod
    def _serializer():
        return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="password-reset")

    def get_reset_token(self) -> str:
        # Binding to the current hash makes the token invalid once the password changes.
        return self._serializer().dumps({"uid": self.id, "ph": self.password_hash[-16:]})

    @classmethod
    def verify_reset_token(cls, token: str, max_age: int | None = None):
        max_age = max_age or current_app.config["PASSWORD_RESET_MAX_AGE"]
        try:
            data = cls._serializer().loads(token, max_age=max_age)
        except (SignatureExpired, BadSignature):
            return None
        user = db.session.get(cls, data.get("uid"))
        if user is None or user.password_hash[-16:] != data.get("ph"):
            return None
        return user

    def __str__(self):
        return self.email or ""

    def __repr__(self):
        return f"<User {self.email}>"
