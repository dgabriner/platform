"""Deal rooms: one private thread per (listing, interested buyer), with messages, read marks
and shared documents. Parties: the buyer (or the broker acting as buyer), the listing's seller
(its owner) and, when a broker brought the buyer, that broker. Managers can read every room."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class Room(WorkspaceScoped, db.Model):
    __tablename__ = "brk_rooms"
    __table_args__ = (db.UniqueConstraint("listing_id", "buyer_id", name="uq_brk_rooms_listing_buyer"),)

    id = db.Column(db.Integer, primary_key=True)
    listing_id = db.Column(db.Integer, db.ForeignKey("brk_listings.id"), nullable=False, index=True)
    buyer_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=False, index=True)
    seller_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=False, index=True)
    broker_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=True, index=True)
    stage = db.Column(db.String(20), nullable=False, default="inquiry")
    buyer_reveal_at = db.Column(db.DateTime, nullable=True)
    seller_reveal_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)
    last_message_at = db.Column(db.DateTime, nullable=True, index=True)

    listing = db.relationship("Listing")
    buyer = db.relationship("Member", foreign_keys=[buyer_id])
    seller = db.relationship("Member", foreign_keys=[seller_id])
    broker = db.relationship("Member", foreign_keys=[broker_id])
    messages = db.relationship("Message", back_populates="room", cascade="all, delete-orphan",
                               passive_deletes=True, order_by="Message.id")

    @property
    def revealed(self) -> bool:
        return self.buyer_reveal_at is not None and self.seller_reveal_at is not None

    def party_ids(self) -> set[int]:
        return {i for i in (self.buyer_id, self.seller_id, self.broker_id) if i is not None}

    def side_of(self, member) -> str | None:
        """'buyer', 'seller' or 'broker' for a party, else None (managers are not a side)."""
        if member is None:
            return None
        if member.id == self.buyer_id:
            return "buyer"
        if member.id == self.seller_id:
            return "seller"
        if member.id == self.broker_id:
            return "broker"
        return None

    def __repr__(self):
        return f"<Room {self.id} listing={self.listing_id} {self.stage}>"


class Message(WorkspaceScoped, db.Model):
    __tablename__ = "brk_messages"

    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("brk_rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=True, index=True)
    kind = db.Column(db.String(10), nullable=False, default="text")  # text | system | proposal
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    # kind "proposal": the structured terms this line stands for in the conversation
    proposal_id = db.Column(db.Integer, db.ForeignKey("brk_proposals.id", ondelete="SET NULL"), nullable=True,
                            index=True)

    room = db.relationship("Room", back_populates="messages")
    sender = db.relationship("Member")
    proposal = db.relationship("Proposal")


class RoomRead(WorkspaceScoped, db.Model):
    """When a member last opened a room; messages after it count as unread."""

    __tablename__ = "brk_room_reads"
    __table_args__ = (db.UniqueConstraint("room_id", "member_id", name="uq_brk_room_reads_room_member"),)

    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("brk_rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    member_id = db.Column(db.Integer, db.ForeignKey("brk_members.id", ondelete="CASCADE"), nullable=False,
                          index=True)
    last_read_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class Document(WorkspaceScoped, db.Model):
    """A file shared in a room after the reveal. The bytes live in BROKERAGE_UPLOAD_DIR under
    `stored_name` (random); `filename` is the cleaned original name used for the download."""

    __tablename__ = "brk_documents"

    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("brk_rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    uploader_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=False, index=True)
    filename = db.Column(db.String(160), nullable=False)
    stored_name = db.Column(db.String(80), nullable=False, unique=True)
    content_type = db.Column(db.String(100), nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False)
    sha256 = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    room = db.relationship("Room")
    uploader = db.relationship("Member")
