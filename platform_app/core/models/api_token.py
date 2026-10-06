"""Service accounts (bots) and scoped API tokens.

A ServiceAccount lives in one workspace and has a role ceiling there. An ApiToken belongs to a
user or a service account, is pinned to one workspace and carries scopes such as
"greetings:read". Only the SHA-256 hash of a token is stored, plus a short prefix for display.
"""
import hashlib
import secrets
from datetime import datetime

from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

TOKEN_PREFIX = "hdbt_"          # new scoped tokens (legacy user tokens start with "hdb_")
DISPLAY_PREFIX_LEN = 12          # "hdbt_" + 7 characters
SERVICE_ACCOUNT_CEILINGS = ("viewer", "member", "admin")  # bots never get "owner"


class ServiceAccount(db.Model):
    """A non-human principal. flask-login treats it like a user while one of its tokens is used."""
    __tablename__ = "service_accounts"
    __table_args__ = (db.UniqueConstraint("workspace_id", "name"),)

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    workspace_id = db.Column(db.Integer, db.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False,
                             index=True)
    role_ceiling = db.Column(db.String(20), nullable=False, default="viewer")
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    disabled = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    workspace = db.relationship("Workspace")
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    tokens = db.relationship("ApiToken", back_populates="service_account", cascade="all, delete-orphan",
                             passive_deletes=True)

    # --- flask-login principal interface -----------------------------------------------
    is_service_account = True
    is_authenticated = True
    is_anonymous = False
    email = None

    @property
    def is_active(self) -> bool:
        return not self.disabled

    def get_id(self):  # never stored in a session; tokens are checked on every request
        return f"sa:{self.id}"

    def has_role(self, *roles: str) -> bool:
        from platform_app.core.workspaces import role_at_least, role_of
        mine = role_of(self)
        return bool(roles) and any(role_at_least(mine, r) for r in roles)

    is_owner = False
    is_platform_owner = False

    def __str__(self):
        return f"{self.name} (bot)"

    def __repr__(self):
        return f"<ServiceAccount {self.name} ws={self.workspace_id}>"


class ApiToken(db.Model):
    __tablename__ = "api_tokens"
    __table_args__ = (
        db.CheckConstraint("(user_id IS NULL) <> (service_account_id IS NULL)", name="one_owner"),
    )

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False, default="")
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    prefix = db.Column(db.String(16), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    service_account_id = db.Column(db.Integer, db.ForeignKey("service_accounts.id", ondelete="CASCADE"),
                                   nullable=True, index=True)
    workspace_id = db.Column(db.Integer, db.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False,
                             index=True)
    scopes = db.Column(db.JSON, nullable=False, default=list)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime, nullable=True)
    last_used_at = db.Column(db.DateTime, nullable=True)
    revoked_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship("User", foreign_keys=[user_id])
    service_account = db.relationship("ServiceAccount", back_populates="tokens")
    workspace = db.relationship("Workspace")
    created_by = db.relationship("User", foreign_keys=[created_by_id])

    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    @classmethod
    def issue(cls, *, workspace, scopes, user=None, service_account=None, expires_at: datetime | None = None,
              name: str = "", created_by=None):
        """Create a token row and return (row, plaintext). The plaintext is not stored anywhere."""
        plaintext = TOKEN_PREFIX + secrets.token_urlsafe(32)
        row = cls(token_hash=cls.hash_token(plaintext), prefix=plaintext[:DISPLAY_PREFIX_LEN], user=user,
                  service_account=service_account, workspace=workspace, scopes=sorted(set(scopes)),
                  expires_at=expires_at, name=name or "", created_by=created_by)
        db.session.add(row)
        return row, plaintext

    @classmethod
    def find(cls, plaintext: str):
        if not plaintext or not plaintext.startswith(TOKEN_PREFIX):
            return None
        return db.session.execute(db.select(cls).filter_by(token_hash=cls.hash_token(plaintext))).scalar()

    @property
    def principal(self):
        return self.service_account if self.service_account_id else self.user

    @property
    def owner_label(self) -> str:
        return str(self.service_account) if self.service_account_id else (self.user.email if self.user else "?")

    def problem(self, now=None) -> str | None:
        """Why this token cannot be used right now, or None if it can."""
        now = now or utcnow()
        if self.revoked_at is not None:
            return "revoked"
        if self.expires_at is not None and self.expires_at <= now:
            return "expired"
        p = self.principal
        if p is None or not p.is_active:
            return "disabled"
        if self.service_account_id and self.service_account.workspace_id != self.workspace_id:
            return "disabled"
        if self.user_id is not None:
            from platform_app.core.workspaces import membership
            if membership(self.user, self.workspace_id) is None:
                return "membership revoked"
        return None

    @property
    def status(self) -> str:
        return self.problem() or "active"

    def allows(self, scope: str) -> bool:
        from platform_app.core.scopes import PLATFORM_OWNER_SCOPES, scope_matches
        if scope in PLATFORM_OWNER_SCOPES:
            p = self.principal
            if p is None or not getattr(p, "is_platform_owner", False):
                return False   # shared-data writes: only the platform owner's own tokens
        return any(scope_matches(granted, scope) for granted in (self.scopes or []))

    def __repr__(self):
        return f"<ApiToken {self.prefix}... {self.owner_label}>"
