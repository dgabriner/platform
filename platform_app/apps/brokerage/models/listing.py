"""Deal listings (posted by sellers or brokers) and deal shares (a broker sends a deal to a contact)."""
import datetime as dt

from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class Listing(WorkspaceScoped, db.Model):
    """One energy deal offered for sale. `ref` is the public id (D-K7F2Q); the owner stays
    anonymous: pages show owner.public_label, never the owner's name, phone or company."""

    __tablename__ = "brk_listings"
    __table_args__ = (db.UniqueConstraint("workspace_id", "ref", name="uq_brk_listings_workspace_ref"),)

    id = db.Column(db.Integer, primary_key=True)
    ref = db.Column(db.String(12), nullable=False)
    owner_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=False, index=True)
    energy_type = db.Column(db.String(30), nullable=False, index=True)
    region = db.Column(db.String(20), nullable=False, index=True)
    state = db.Column(db.String(2), nullable=True)
    delivery_point = db.Column(db.String(80), nullable=True)
    quantity = db.Column(db.Float, nullable=False)
    quantity_unit = db.Column(db.String(10), nullable=False, default="MWh")
    shape = db.Column(db.String(20), nullable=False, default="")
    start_date = db.Column(db.Date, nullable=False, index=True)
    term_months = db.Column(db.Integer, nullable=False)
    price = db.Column(db.Float, nullable=True)
    price_type = db.Column(db.String(20), nullable=False, default="negotiable")
    total_value = db.Column(db.Float, nullable=True)
    details = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="active", index=True)
    # The poster's own statement of commitment: "indicative" (a level to discuss) or "firm" (they
    # say they will deal on these terms until firm_until). After firm_until it reads as indicative.
    firmness = db.Column(db.String(12), nullable=False, default="indicative", server_default="indicative")
    firm_until = db.Column(db.DateTime, nullable=True)
    is_sample = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    owner = db.relationship("Member", foreign_keys=[owner_id])

    @property
    def end_date(self) -> dt.date:
        """Last month of delivery: start_date plus term_months, minus one day."""
        y, m = divmod(self.start_date.month - 1 + int(self.term_months or 0), 12)
        first_after = dt.date(self.start_date.year + y, m + 1, 1)
        return first_after - dt.timedelta(days=1)

    def is_firm(self, now=None) -> bool:
        """Firm right now: marked firm and its time limit has not passed."""
        return (self.firmness == "firm" and self.firm_until is not None
                and self.firm_until > (now or utcnow()))

    def __repr__(self):
        return f"<Listing {self.ref} {self.energy_type} {self.region} {self.status}>"


class Share(WorkspaceScoped, db.Model):
    """A broker sent a listing to someone: a member (to_member_id, gets a notification and a
    "Shared with me" row) or a contact who is not a member yet (invite_id, a single-use join link
    the broker texts from their own phone)."""

    __tablename__ = "brk_shares"

    id = db.Column(db.Integer, primary_key=True)
    listing_id = db.Column(db.Integer, db.ForeignKey("brk_listings.id"), nullable=False, index=True)
    from_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=False, index=True)
    contact_id = db.Column(db.Integer, db.ForeignKey("brk_contacts.id", ondelete="SET NULL"), nullable=True)
    to_member_id = db.Column(db.Integer, db.ForeignKey("brk_members.id"), nullable=True, index=True)
    invite_id = db.Column(db.Integer, db.ForeignKey("brk_invites.id"), nullable=True)
    note = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    seen_at = db.Column(db.DateTime, nullable=True)

    listing = db.relationship("Listing")
    sender = db.relationship("Member", foreign_keys=[from_id])
    to_member = db.relationship("Member", foreign_keys=[to_member_id])
    contact = db.relationship("Contact")
    invite = db.relationship("BrkInvite")
