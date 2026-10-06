"""Owner-created, single-use, expiring invites into a workspace with a role.

Only a SHA-256 hash of the invite token is stored; the link (/invite/<token>) is shown once
when the invite is created. Accepting marks it used, so it works exactly once.
"""
import hashlib

from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

INVITE_PREFIX_LEN = 8


def hash_invite_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Invite(db.Model):
    __tablename__ = "invites"

    id = db.Column(db.Integer, primary_key=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    prefix = db.Column(db.String(16), nullable=False)  # first characters, for lists only
    workspace_id = db.Column(db.Integer, db.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False,
                             index=True)
    role = db.Column(db.String(20), nullable=False, default="viewer")
    email = db.Column(db.String(255))  # optional: only this address may accept
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime)
    used_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    revoked_at = db.Column(db.DateTime)

    workspace = db.relationship("Workspace")
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    used_by = db.relationship("User", foreign_keys=[used_by_id])

    @classmethod
    def find(cls, token: str):
        if not token:
            return None
        return db.session.execute(db.select(cls).filter_by(token_hash=hash_invite_token(token))).scalar()

    @property
    def status(self) -> str:
        if self.used_at is not None:
            return "used"
        if self.revoked_at is not None:
            return "revoked"
        if self.expires_at <= utcnow():
            return "expired"
        return "open"

    def __repr__(self):
        return f"<Invite {self.prefix} {self.workspace_id}:{self.role} {self.status}>"
