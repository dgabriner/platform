"""Brokerage test helpers.

    def test_x(client, brk):
        seller = brk.member("seller")
        buyer = brk.member("buyer")
        listing = brk.listing(seller)
        room = brk.room(listing, buyer)
        brk.login(client, buyer)          # signs in through core /login (test password)

Phones are fictional (555-01xx in several area codes). Every member's PIN is brk.PIN.
"""
import datetime as dt
import itertools

import pytest

from platform_app.apps.brokerage import access, services
from platform_app.apps.brokerage.models.listing import Listing
from platform_app.apps.brokerage.models.room import Message, Room
from platform_app.core.extensions import db

_AREAS = ("202", "212", "312", "415", "512", "617", "713", "808")
TEST_PASSWORD = "password123"


class Brk:
    PIN = "2468"

    def __init__(self):
        self._n = itertools.count()

    def phone(self) -> str:
        n = next(self._n)
        return f"+1{_AREAS[(n // 100) % len(_AREAS)]}5550{100 + n % 100}"

    def member(self, role="buyer", *, name=None, phone=None, pin=None, manager=False, company=None, status="active"):
        phone = phone or self.phone()
        m = services.create_member(phone=phone, pin=pin or self.PIN, name=name or f"{role.title()} Person",
                                   role=role, company=company, is_manager=manager, password=TEST_PASSWORD)
        m.status = status
        db.session.commit()
        return m

    def manager(self, **kw):
        kw.setdefault("name", "Manager Person")
        return self.member(kw.pop("role", "broker"), manager=True, **kw)

    def listing(self, owner, **kw):
        values = dict(energy_type="power", region="ERCOT", quantity=1000.0, quantity_unit="MWh",
                      start_date=dt.date(2027, 1, 1), term_months=12, price=50.0, price_type="fixed",
                      total_value=50000.0, status="active")
        values.update(kw)
        row = Listing(workspace_id=owner.workspace_id, owner_id=owner.id,
                      ref=values.pop("ref", None) or access.unique_code(Listing, "ref", lambda: "D-" + access.random_code(5)),
                      **values)
        db.session.add(row)
        db.session.commit()
        return row

    def room(self, listing, buyer, *, broker=None, stage="inquiry", revealed=False):
        from platform_app.core.utils import utcnow
        room = Room(workspace_id=listing.workspace_id, listing_id=listing.id, buyer_id=buyer.id,
                    seller_id=listing.owner_id, broker_id=broker.id if broker else None, stage=stage)
        if revealed:
            room.buyer_reveal_at = room.seller_reveal_at = utcnow()
            room.stage = "revealed" if stage == "inquiry" else stage
        db.session.add(room)
        db.session.commit()
        return room

    def message(self, room, sender, body="Hello"):
        from platform_app.core.utils import utcnow
        msg = Message(workspace_id=room.workspace_id, room_id=room.id, sender_id=sender.id if sender else None,
                      kind="text" if sender else "system", body=body)
        room.last_message_at = utcnow()
        db.session.add(msg)
        db.session.commit()
        return msg

    def invite(self, created_by=None, **kw):
        invite, token = services.create_invite(created_by=created_by, **kw)
        db.session.commit()
        return invite, token

    @staticmethod
    def login(client, member, password=TEST_PASSWORD):
        return client.post("/login", data={"email": member.user.email, "password": password})

    @staticmethod
    def logout(client):
        return client.post("/logout")


@pytest.fixture()
def brk(app):
    return Brk()
