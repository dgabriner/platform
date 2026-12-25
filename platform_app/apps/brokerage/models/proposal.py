"""Structured proposals in a deal room: the commercial terms each side puts forward.

A proposal is the buyer's or the seller's statement of terms. Each new one in a room is the next
revision (seq 1, 2, 3...): the first is the opening proposal, later ones are counterproposals,
and putting one forward supersedes whatever was still open. Nothing is ever overwritten, so the
room keeps the full history and any two revisions can be compared field by field.

Commitment is the author's own statement: "indicative" (a level to talk about) or "firm" (the
author says they will agree to these terms until `expires_at`). The other principal can accept
an open, unexpired proposal; that records "terms agreed" with who and when. Counterparty does not
execute, confirm or settle anything: binding effect comes from the parties' own agreements.

status: open, superseded (a later revision replaced it), withdrawn (its author took it back),
accepted (the other side agreed). Expiry is worked out from `expires_at`, never stored.
"""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class Proposal(WorkspaceScoped, db.Model):
    __tablename__ = "brk_proposals"
    __table_args__ = (db.UniqueConstraint("room_id", "seq", name="uq_brk_proposals_room_seq"),)

    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("brk_rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=False, index=True)
    seq = db.Column(db.Integer, nullable=False)
    side = db.Column(db.String(10), nullable=False)          # buyer | seller, at the time it was made
    quantity = db.Column(db.Float, nullable=False)
    quantity_unit = db.Column(db.String(10), nullable=False)
    price = db.Column(db.Float, nullable=True)
    price_type = db.Column(db.String(20), nullable=False, default="fixed")
    start_date = db.Column(db.Date, nullable=False)
    term_months = db.Column(db.Integer, nullable=False)
    shape = db.Column(db.String(20), nullable=False, default="")
    firmness = db.Column(db.String(12), nullable=False, default="indicative")
    expires_at = db.Column(db.DateTime, nullable=True)
    conditions = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(12), nullable=False, default="open")
    responded_by_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=True)
    responded_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    room = db.relationship("Room")
    author = db.relationship("Member", foreign_keys=[author_id])
    responded_by = db.relationship("Member", foreign_keys=[responded_by_id])

    @property
    def energy_type(self) -> str:
        """The listing's energy type (price units for MW depend on it)."""
        return self.room.listing.energy_type

    def expired(self, now=None) -> bool:
        return self.status == "open" and self.expires_at is not None and self.expires_at <= (now or utcnow())

    def is_live(self, now=None) -> bool:
        return self.status == "open" and not self.expired(now)

    def __repr__(self):
        return f"<Proposal {self.id} room={self.room_id} #{self.seq} {self.status}>"
