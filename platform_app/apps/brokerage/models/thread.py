"""Direct texts between two members who know each other (iMessage style), separate from deal rooms.

A thread joins exactly two members, stored with the lower member id in member_a_id so a pair has one
thread. Both people see each other's real name: a thread only opens between members who already know
each other (see queries.can_text). Read receipts come from a_read_at / b_read_at.
"""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class Thread(WorkspaceScoped, db.Model):
    __tablename__ = "brk_threads"
    __table_args__ = (
        db.UniqueConstraint("workspace_id", "member_a_id", "member_b_id", name="uq_brk_threads_pair"),
        db.CheckConstraint("member_a_id < member_b_id", name="ordered_pair"),
    )

    id = db.Column(db.Integer, primary_key=True)
    member_a_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=False, index=True)
    member_b_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=False, index=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=True)
    a_read_at = db.Column(db.DateTime, nullable=True)
    b_read_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_message_at = db.Column(db.DateTime, nullable=True, index=True)

    member_a = db.relationship("Member", foreign_keys=[member_a_id])
    member_b = db.relationship("Member", foreign_keys=[member_b_id])
    messages = db.relationship("ThreadMessage", back_populates="thread", cascade="all, delete-orphan",
                               passive_deletes=True, order_by="ThreadMessage.id")

    @staticmethod
    def ordered(id1: int, id2: int) -> tuple[int, int]:
        return (id1, id2) if id1 < id2 else (id2, id1)

    def has(self, member) -> bool:
        return member is not None and member.id in (self.member_a_id, self.member_b_id)

    def other_id(self, member) -> int:
        return self.member_b_id if member.id == self.member_a_id else self.member_a_id

    def other(self, member):
        return self.member_b if member.id == self.member_a_id else self.member_a

    def read_at_for(self, member):
        return self.a_read_at if member.id == self.member_a_id else self.b_read_at

    def mark_read(self, member, when=None) -> None:
        when = when or utcnow()
        if member.id == self.member_a_id:
            self.a_read_at = when
        elif member.id == self.member_b_id:
            self.b_read_at = when

    def __repr__(self):
        return f"<Thread {self.id} {self.member_a_id}-{self.member_b_id}>"


class ThreadMessage(WorkspaceScoped, db.Model):
    __tablename__ = "brk_thread_messages"
    __table_args__ = (db.UniqueConstraint("thread_id", "client_token", name="uq_brk_thread_messages_client_token"),)

    id = db.Column(db.Integer, primary_key=True)
    thread_id = db.Column(db.Integer, db.ForeignKey("brk_threads.id", ondelete="CASCADE"), nullable=False, index=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=False, index=True)
    body = db.Column(db.Text, nullable=False)
    # Random id the phone sends with each text, so a double tap or a retried request stores it once.
    client_token = db.Column(db.String(40), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    thread = db.relationship("Thread", back_populates="messages")
    sender = db.relationship("Member")
