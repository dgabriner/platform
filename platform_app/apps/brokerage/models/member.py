"""Brokerage members (a phone identity on top of a core User) and invites (QR, share, PIN reset).

Real identity (display_name, phone_e164, company) is private: pages show `handle` until both
sides of a deal room agree to reveal. Only managers see identities everywhere.
"""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class Member(WorkspaceScoped, db.Model):
    __tablename__ = "brk_members"
    __table_args__ = (
        db.UniqueConstraint("workspace_id", "phone_e164", name="uq_brk_members_workspace_phone"),
        db.UniqueConstraint("workspace_id", "handle", name="uq_brk_members_workspace_handle"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
                        unique=True, index=True)
    phone_e164 = db.Column(db.String(20), nullable=False)
    pin_hash = db.Column(db.String(255), nullable=False)
    display_name = db.Column(db.String(120), nullable=False)
    company = db.Column(db.String(160), nullable=True)
    handle = db.Column(db.String(8), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="buyer")
    is_manager = db.Column(db.Boolean, nullable=False, default=False)
    status = db.Column(db.String(20), nullable=False, default="active")
    failed_pins = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime, nullable=True)
    hard_locked = db.Column(db.Boolean, nullable=False, default=False)
    invite_id = db.Column(db.Integer, nullable=True)  # the invite used to join (no FK: invites point here)
    invited_by_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=True)
    last_login_at = db.Column(db.DateTime, nullable=True)
    is_sample = db.Column(db.Boolean, nullable=False, default=False)  # made by `flask brokerage seed-market`
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User")
    invited_by = db.relationship("Member", remote_side=[id])

    @property
    def is_active_member(self) -> bool:
        return self.status == "active"

    @property
    def role_label(self) -> str:
        from platform_app.apps.brokerage.constants import ROLES, label
        return label(ROLES, self.role, default=None)

    @property
    def public_label(self) -> str:
        """What other members see before a reveal, e.g. "Seller K7F2"."""
        return f"{self.role_label} {self.handle}"

    def __repr__(self):
        return f"<Member {self.handle} {self.role}{' manager' if self.is_manager else ''}>"


class BrkInvite(WorkspaceScoped, db.Model):
    """A link (shown as a QR code) that lets new people join, or resets one member's PIN.

    Only sha256(token) is stored. kind "join": up to max_uses sign-ups until expires_at;
    role "" lets the registrant choose seller, buyer or broker; never grants manager.
    kind "pin_reset": single use, for member_id only."""

    __tablename__ = "brk_invites"

    id = db.Column(db.Integer, primary_key=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True, index=True)
    token_prefix = db.Column(db.String(12), nullable=False)
    kind = db.Column(db.String(20), nullable=False, default="join")
    role = db.Column(db.String(20), nullable=False, default="")
    label = db.Column(db.String(120), nullable=False, default="")
    max_uses = db.Column(db.Integer, nullable=False, default=1)
    uses = db.Column(db.Integer, nullable=False, default=0)
    expires_at = db.Column(db.DateTime, nullable=False)
    revoked_at = db.Column(db.DateTime, nullable=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=True, index=True)
    member_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=True, index=True)
    listing_id = db.Column(db.Integer, db.ForeignKey("brk_listings.id"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    created_by = db.relationship("Member", foreign_keys=[created_by_id])
    member = db.relationship("Member", foreign_keys=[member_id])
    listing = db.relationship("Listing", foreign_keys=[listing_id])

    def usable(self, now=None) -> bool:
        now = now or utcnow()
        return (self.revoked_at is None and self.uses < self.max_uses
                and self.expires_at is not None and self.expires_at > now)

    @property
    def state(self) -> str:
        if self.revoked_at is not None:
            return "revoked"
        if self.uses >= self.max_uses:
            return "used up"
        if self.expires_at <= utcnow():
            return "expired"
        return "active"

    def __repr__(self):
        return f"<BrkInvite {self.token_prefix} {self.kind} {self.uses}/{self.max_uses}>"
