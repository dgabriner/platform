"""Sample market data for the Anonymous Brokerage, and the way to remove it again.

    seed_market(broker_phone=None)   reference prices, about 10 fictional members, the sample listings
                                     from seed_data.LISTINGS, deal rooms at every stage and, when a
                                     primary broker's phone is given, that broker's sample contacts,
                                     shares, broker rooms and direct texts
    refresh_refs()                   reload only the MarketRef rows from seed_data.INDICATORS
    clear_samples()                  delete every sample row and nothing else

`flask brokerage seed-market --yes` and `flask brokerage clear-samples --yes` (views/cli.py) call these;
tests call them directly. Callers commit (or roll back on SeedError). The module is not called seed.py
because the package's __init__ already defines seed(), the `flask seed` hook, and a submodule of that
name would replace it.

Every member, listing and contact made here has is_sample True, so pages show the "Sample" pill and
clear_samples finds them. Names are obviously fictional ("Sample Buyer: Midwest Utility Co-op"), phones
are in the reserved 555-0100..0199 range in area codes 303, 404, 503, 602 and 703, and PINs are random
and never shown, so nobody signs in as a sample member. Nothing about the primary broker is in this
file: their phone comes from the prompt at run time and is only used to find their member row.
"""
from __future__ import annotations

import datetime as dt
import secrets

from sqlalchemy import or_

from platform_app.apps.brokerage import access, queries, seed_data, services
from platform_app.apps.brokerage.constants import TOTAL_VALUE_MAX
from platform_app.apps.brokerage.models.contact import Contact
from platform_app.apps.brokerage.models.listing import Listing, Share
from platform_app.apps.brokerage.models.market import MarketRef
from platform_app.apps.brokerage.models.member import BrkInvite, Member
from platform_app.apps.brokerage.models.room import Document, Message, Room, RoomRead
from platform_app.apps.brokerage.models.thread import Thread, ThreadMessage
from platform_app.core.extensions import db
from platform_app.core.numbers import parse_finite, parse_int
from platform_app.core.utils import utcnow


class SeedError(ValueError):
    """A problem the person running the seed can fix (message fit to show)."""


# --- sample members (key, role, display name, company, phone) -------------------------------------
MEMBERS = (
    ("mesa", "seller", "Sample Seller: Mesa Ridge Wind", "Mesa Ridge Sample Wind", "+13035550141"),
    ("prairie", "seller", "Sample Seller: Prairie Lantern Solar", "Prairie Lantern Sample Solar", "+14045550142"),
    ("bluewater", "seller", "Sample Seller: Bluewater Gas Marketing", "Bluewater Sample Gas", "+15035550143"),
    ("copper", "seller", "Sample Seller: Copper Flats Storage", "Copper Flats Sample Storage", "+16025550144"),
    ("northgate", "seller", "Sample Seller: Northgate Carbon Desk", "Northgate Sample Carbon", "+17035550145"),
    ("tidewater", "seller", "Sample Seller: Tidewater Power Trading", "Tidewater Sample Power", "+13035550146"),
    ("midwest", "buyer", "Sample Buyer: Midwest Utility Co-op", "Midwest Utility Sample Co-op", "+14045550151"),
    ("harbor", "buyer", "Sample Buyer: Harbor City Data Campus", "Harbor City Sample Data", "+15035550152"),
    ("valley", "buyer", "Sample Buyer: Valley Schools Energy Pool", "Valley Schools Sample Pool", "+16025550153"),
    ("granite", "broker", "Sample Broker: Granite Line Energy", "Granite Line Sample Brokers", "+17035550161"),
)
SELLER_KEYS = tuple(k for k, role, *_ in MEMBERS if role == "seller")
BROKER_LISTING_EVERY = 20  # listings 19 and 39 belong to the sample broker, the rest to sellers in turn

# Units where quantity x price is the deal's total (MW deals are priced per MW-month or per MWh).
TOTAL_UNITS = ("MWh", "REC", "tCO2e", "MMBtu")

# Start month hints found in a delivery point; anything else is spread over Jan 2027 to Aug 2028.
_START_HINTS = (
    (("2028/29",), dt.date(2028, 6, 1)),
    (("Jun 2027", "2027/28"), dt.date(2027, 6, 1)),
    (("Dec-27", "Dec-2027"), dt.date(2027, 12, 1)),
    (("Cal-27", "Cal-2027", "Cal 2027", "Jan 2027"), dt.date(2027, 1, 1)),
    (("COD 2028",), dt.date(2028, 7, 1)),
)
_SPREAD_MONTHS = 20

# --- deal rooms between sample buyers and sellers --------------------------------------------------
# Each script step: ("interest",) | (side, text) with side buyer/seller/broker | ("reveal", side)
# | ("both",) | ("move", stage, side). Pre-reveal text names nobody and carries no phone or email.
ROOMS = (
    dict(match=dict(energy_type="carbon", region="NYISO"), buyer="harbor", days_ago=9, script=(
        ("interest",),
        ("buyer", "Is the full 50,000 available, or would you split it?"),
        ("seller", "We can split into 10,000 lots. 38.90 holds for the full block."),
        ("buyer", "Can you do 25,000 V2026 at 38.40 if we settle in January?"),
        ("propose", "buyer", dict(price=38.40, quantity=25000, hours=48, conditions="Settlement in January 2027.")),
        ("seller", "38.65 for 25,000 with January settlement works for us."),
        ("propose", "seller", dict(price=38.65, quantity=25000, firm=True, hours=24,
                                   conditions="Settlement in January 2027.")),
        ("buyer", "Let me take that to our risk committee on Thursday."),
    )),
    dict(match=dict(energy_type="recs", region="PJM", price=24.5), buyer="midwest", days_ago=3, script=(
        ("interest",),
        ("buyer", "Are these EY2027 Class I and already in GATS?"),
        ("buyer", "We could take all 25,000 if the transfer happens before the end of March."),
    )),
    dict(match=dict(energy_type="renewable_ppa", region="ERCOT", price=45), buyer="harbor", days_ago=14, script=(
        ("interest",),
        ("buyer", "What is the P50 output, and is there a basis cap at the hub?"),
        ("seller", "P50 is about 520 GWh a year. No cap, but we can talk about a shared basis band."),
        ("buyer", "Thanks. Happy to share names so we can see the 8760 profile."),
        ("reveal", "buyer"),
        ("reveal", "seller"),
        ("both",),
        ("seller", "Sending the 8760 profile and our draft term sheet this afternoon."),
    )),
    dict(match=dict(energy_type="natural_gas", price=3.04), buyer="midwest", days_ago=3, script=(
        ("interest",),
        ("buyer", "Would you price the Cal-27 strip at 2.98 for the full 10,000 a day? 3.01 is our ceiling."),
        ("propose", "seller", dict(price=3.01, firm=True, hours=4, conditions="Under our NAESB base contract.")),
        ("accept", "buyer"),
        ("reveal", "buyer"),
        ("reveal", "seller"),
        ("both",),
        ("move", "contract", "seller"),
    )),
    dict(match=dict(energy_type="power", region="ERCOT"), buyer="valley", days_ago=5, script=(
        ("interest",),
        ("buyer", "Is 39.00 firm for Cal-27 around the clock at North Hub?"),
        ("seller", "Firm for the full 25 MW. We can shape it to your load if you need."),
        ("reveal", "buyer"),
        ("reveal", "seller"),
        ("both",),
        ("move", "contract", "buyer"),
        ("move", "closed", "seller"),
    )),
    dict(match=dict(energy_type="carbon", region="OTHER", price=13.25), buyer="harbor", days_ago=12, script=(
        ("interest",),
        ("buyer", "Would you take 12.50 for the whole lot?"),
        ("seller", "13.25 is firm on this one, sorry."),
        ("move", "declined", "seller"),
    )),
    dict(match=dict(energy_type="other", region="PJM"), buyer="midwest", days_ago=6, script=(
        ("interest",),
        ("buyer", "Is this UCAP for the whole 2027/28 delivery year?"),
        ("seller", "Yes, June 2027 through May 2028, 50 MW flat."),
        ("buyer", "Could you price 25 MW instead of 50?"),
        ("propose", "buyer", dict(quantity=25, hours=None)),
        ("seller", "We prefer the full block, but 25 MW works at a small premium."),
        ("propose", "seller", dict(quantity=25, price_factor=1.03, hours=168)),
    )),
    dict(match=dict(energy_type="recs", region="ISONE", price=38.5), buyer="valley", days_ago=2, script=(
        ("interest",),
        ("buyer", "Interested in 5,000 of the V2026 Class I. Any flexibility on transfer timing?"),
        ("propose", "buyer", dict(quantity=5000, price_delta=-0.75, hours=168,
                                  conditions="Transfer in NEPOOL-GIS by end of Q2 2027.")),
        ("buyer", "We could also take the full 10,000 if the price comes down a little."),
    )),
)

# --- the primary broker's sample book --------------------------------------------------------------
# Contacts that point at sample members (by key), so the broker can text them; then fictional others.
BROKER_MEMBER_CONTACTS = (
    ("northgate", "Carbon desk, quick on RGGI and CCA."),
    ("prairie", "Solar RECs, NJ and PJM Tier 1."),
    ("harbor", "Data campus, wants an ERCOT VPPA."),
    ("midwest", "Co-op, buys PJM capacity and RECs."),
    ("valley", "School district pool, wind and RECs."),
)
BROKER_OTHER_CONTACTS = (
    ("Sample Contact: Alder Creek Hospital Energy", "Alder Creek Sample Hospital", "+13035550171",
     "Wants fixed price power for 2027."),
    ("Sample Contact: Juniper Flats Ag Co-op", "Juniper Flats Sample Co-op", "+14045550172",
     "Irrigation load, summer heavy."),
    ("Sample Contact: Ridgeline Cold Storage", "Ridgeline Sample Cold Storage", "+15035550173",
     "Asked about storage tolls."),
    ("Sample Contact: Seabright County Schools", "Seabright Sample Schools", "+16025550174",
     "Board meets monthly; slow to sign."),
    ("Sample Contact: Ironwood Cement Works", "Ironwood Sample Cement", "+17035550175",
     "Needs carbon allowances each December."),
    ("Sample Contact: Lakeshore Transit District", "Lakeshore Sample Transit", "+13035550176",
     "Interested in LCFS credits."),
    ("Sample Contact: Pinecrest Data Hall", "Pinecrest Sample Data", "+14045550177",
     "New load in 2028, wants solar."),
)
# Broker rooms: the broker brought a sample buyer (a share first, then the room). The broker's
# read mark sits at `read_upto` (an index into the script) so the last room has something new.
BROKER_ROOMS = (
    dict(match=dict(energy_type="recs", region="PJM", price=28.4), buyer="midwest", days_ago=5, read_upto=None,
         note="Tri-qualified strip, fits your 2028 to 2030 need.", script=(
             ("interest",),
             ("broker", "My client needs 10,000 a year for 2028 to 2030. Is the strip still available?"),
             ("seller", "It is. 28.40 for the full strip, delivered each June."),
             ("buyer", "Could you do 28.10 if we commit to all three years today?"),
             ("seller", "28.25 and we have a deal on terms."),
             ("broker", "Thanks. Let us confirm with the board and come back by Friday."),
         )),
    dict(match=dict(energy_type="renewable_ppa", region="SPP", price=47), buyer="valley", days_ago=2, read_upto=1,
         note="Wind PPA in SPP North, could cover part of your load.", script=(
             ("interest",),
             ("broker", "Bringing in a school district client. They want about 40 MW of the 150 MW."),
             ("buyer", "We would need delivery to start in the second half of 2027."),
         )),
)
# Direct texts with sample members: ("me" = the broker, "them" = the sample member). `unread` threads
# end with a text from them that the broker has not read yet.
BROKER_THREADS = (
    dict(member="northgate", unread=True, days=3, ends_hours_ago=2, texts=(
        ("them", "Morning. Any RGGI V2026 bids on your side after the auction?"),
        ("me", "Two utilities looking. Best bid I have is 38.35 for 20,000."),
        ("them", "We are offered at 38.90. The auction cleared 38.52, so 38.35 feels light."),
        ("me", "Agreed. Can you show 38.70 on 20,000 and I will push them?"),
        ("them", "38.70 for 20,000, good through Friday."),
        ("me", "Sending it over now."),
        ("me", "They came back at 38.55 with settlement in January."),
        ("them", "Meet at 38.62 and we are done."),
        ("me", "Let me try that."),
        ("them", "Any word? Another desk is asking about the same allowances."),
    )),
    dict(member="prairie", unread=False, days=5, ends_hours_ago=26, texts=(
        ("me", "Where are you on NJ Class I EY2027 these days?"),
        ("them", "Offering 24.25 for up to 15,000. The BPU news took some air out."),
        ("me", "I have a buyer at 23.75 for 10,000."),
        ("them", "Can you get them to 24?"),
        ("me", "I think 23.90 gets it done."),
        ("them", "Fine at 23.90 for 10,000 if they settle by the end of February."),
        ("me", "Great. I will write it up."),
        ("them", "Thanks. Send the confirm when you have it."),
        ("me", "Will do, should be today."),
    )),
    dict(member="harbor", unread=True, days=2, ends_hours_ago=1, texts=(
        ("them", "Looking at that ERCOT solar VPPA again. Is the strike still around 45?"),
        ("me", "Yes, 45 at West Hub settlement, 84 months."),
        ("them", "Our board wants a basis cap. Is that possible?"),
        ("me", "The seller said no cap, but a shared basis band is on the table."),
        ("them", "How wide a band?"),
        ("me", "I will ask. My guess is plus or minus 3 dollars."),
        ("them", "That could work. We also need the 8760 before we commit."),
        ("me", "They share it after both sides agree to reveal in the deal room."),
        ("them", "OK, we will agree in the room today."),
        ("them", "Done on our side. Can you nudge them to agree too?"),
    )),
    dict(member="midwest", unread=False, days=6, ends_hours_ago=50, texts=(
        ("them", "Do you have any PJM capacity for 2027/28?"),
        ("me", "One 50 MW UCAP block for the full delivery year."),
        ("them", "Price?"),
        ("me", "Offered near the auction cap, about 10,140 per MW-month."),
        ("them", "Steep, but the auction cleared at the cap. Can we take 25 MW?"),
        ("me", "They prefer the full block. 25 MW is possible at a small premium."),
        ("them", "Ask what the premium is, please."),
        ("me", "Will do. Should hear back tomorrow."),
        ("them", "Thanks."),
        ("me", "They said 2 percent over the full block price for 25 MW."),
        ("them", "Let me run it by our planning team."),
        ("me", "Sounds good."),
    )),
)

# System lines, worded like the deal room's own (views/rooms.py).
_INTEREST = "{name} is interested in {ref}."
_AGREED = "{name} agreed to share who they are."
BOTH_REVEALED = ("Both sides agreed. Names and phone numbers are now shown to you both. "
                 "You can share documents below.")
_MOVE_TEXT = {
    "declined": "{name} declined this inquiry. The room is now closed.",
    "contract": "{name} moved the deal to contract. The listing now shows as under contract.",
    "closed": "{name} marked the deal closed.",
}
_LISTING_STATUS_AFTER = {"contract": "under_contract", "closed": "closed"}
_STEP = dt.timedelta(hours=5)
_ACCEPTED = ("{name} accepted proposal {seq}. Terms agreed and recorded here. "
             "Confirm the deal under your own agreements.")


def _propose(room, listing, author, side, terms: dict, at, proposals: list):
    """A sample proposal on `listing`'s terms with the script's changes; earlier open terms are
    superseded, exactly as views/negotiate.py does it."""
    from platform_app.apps.brokerage.models.proposal import Proposal
    price = terms.get("price", listing.price)
    if price is not None and "price_delta" in terms:
        price = round(price + terms["price_delta"], 3)
    if price is not None and "price_factor" in terms:
        price = round(price * terms["price_factor"], 2)
    for earlier in proposals:
        if earlier.status == "open":
            earlier.status = "superseded"
    hours = terms.get("hours", 24)
    proposal = Proposal(
        workspace_id=room.workspace_id, room_id=room.id, author_id=author.id, seq=len(proposals) + 1, side=side,
        quantity=float(terms.get("quantity", listing.quantity)),  # finite-ok: script constant
        quantity_unit=listing.quantity_unit, price=price,
        price_type=listing.price_type if listing.price_type in ("fixed", "index") else "fixed",
        start_date=listing.start_date, term_months=listing.term_months, shape=listing.shape or "",
        firmness="firm" if terms.get("firm") else "indicative",
        expires_at=at + dt.timedelta(hours=hours) if hours else None,
        conditions=terms.get("conditions"), status="open", created_at=at)
    db.session.add(proposal)
    db.session.flush()
    proposals.append(proposal)
    return proposal


# --- helpers ---------------------------------------------------------------------------------------
def _random_pin() -> str:
    """A strong 6 digit PIN that nobody is told (sample members never sign in)."""
    while True:
        pin = f"{secrets.randbelow(10**6):06d}"
        if not access.pin_problem(pin):
            return pin


def _start_date(row: dict, i: int) -> dt.date:
    point = row.get("delivery_point") or ""
    for needles, day in _START_HINTS:
        if any(n in point for n in needles):
            return day
    m = (i * 7) % _SPREAD_MONTHS
    return dt.date(2027 + m // 12, m % 12 + 1, 1)


def _total(quantity: float, unit: str, price) -> float | None:
    if price is None or unit not in TOTAL_UNITS:
        return None
    total = round(quantity * price, 2)
    return total if 0 <= total <= TOTAL_VALUE_MAX else None


def _matches(listing: Listing, match: dict) -> bool:
    return all(getattr(listing, k) == v for k, v in match.items())


def _counts() -> dict:
    return dict(refs=0, members=0, listings=0, rooms=0, messages=0, contacts=0, shares=0, threads=0, texts=0)


def sample_member_ids(ws_id) -> list[int]:
    return list(db.session.execute(
        db.select(Member.id).where(Member.workspace_id == ws_id, Member.is_sample.is_(True))).scalars())


# --- reference prices ----------------------------------------------------------------------------
def _ref_row(ws_id, row: dict) -> MarketRef:
    value = row.get("value")
    return MarketRef(
        workspace_id=ws_id, name=str(row["name"])[:120], region=row.get("region") or "OTHER",
        energy_type=row.get("energy_type") or "other",
        value=parse_finite(value, field=row["name"]) if value is not None else None,
        value_text=(row.get("value_text") or None), unit=str(row.get("unit") or "")[:30],
        as_of=str(row["as_of"])[:40], source=str(row["source"])[:160], url=(row.get("url") or None),
        confidence=row.get("confidence") or "medium", note=(str(row["note"])[:300] if row.get("note") else None),
        sort_order=parse_int(row.get("sort_order", 100), field="sort_order"), is_sample=True)


def load_refs(ws_id) -> int:
    """Add the sample reference prices unless some are already there. Returns rows added."""
    have = db.session.execute(
        db.select(MarketRef.id).where(MarketRef.workspace_id == ws_id, MarketRef.is_sample.is_(True)).limit(1)
    ).first()
    if have:
        return 0
    for row in seed_data.INDICATORS:
        db.session.add(_ref_row(ws_id, row))
    db.session.flush()
    return len(seed_data.INDICATORS)


def refresh_refs() -> tuple[int, int]:
    """Replace the sample reference prices with seed_data.INDICATORS. Returns (removed, added)."""
    ws_id = access.workspace_id(create=True)
    removed = db.session.execute(
        db.delete(MarketRef).where(MarketRef.workspace_id == ws_id, MarketRef.is_sample.is_(True))
        .execution_options(synchronize_session="fetch")).rowcount
    return removed or 0, load_refs(ws_id)


# --- members and listings ------------------------------------------------------------------------
def ensure_members() -> tuple[dict, int]:
    """{key: Member} for every sample member, creating the missing ones. Returns (members, created)."""
    members, created = {}, 0
    for key, role, name, company, phone in MEMBERS:
        member = services.find_member_by_phone(phone)
        if member is not None and not member.is_sample:
            raise SeedError(f"{access.format_phone(phone)} belongs to a real member, so the sample members "
                            "were not added. Change the sample phones in market_seed.py.")
        if member is None:
            member = services.create_member(phone=phone, pin=_random_pin(), name=name, role=role, company=company)
            member.is_sample = True
            member.status = "active"
            created += 1
        members[key] = member
    db.session.flush()
    return members, created


def ensure_listings(members: dict, now) -> tuple[list[Listing], int]:
    """The sample listings owned by the sample members (made once). Returns (listings, created)."""
    ws_id = access.workspace_id(create=True)
    owner_ids = [m.id for m in members.values()]
    existing = db.session.execute(
        db.select(Listing).where(Listing.workspace_id == ws_id, Listing.owner_id.in_(owner_ids))
        .order_by(Listing.id)).scalars().all()
    if existing:
        return existing, 0
    rows = seed_data.LISTINGS
    n = len(rows)
    made = []
    for i, row in enumerate(rows):
        if i % BROKER_LISTING_EVERY == BROKER_LISTING_EVERY - 1:
            owner = members["granite"]
        else:
            owner = members[SELLER_KEYS[i % len(SELLER_KEYS)]]
        quantity = parse_finite(row["quantity"], min=0, field="quantity")
        price = parse_finite(row["price"], min=0, field="price") if row.get("price") is not None else None
        unit = row.get("quantity_unit") or "MWh"
        created = now - dt.timedelta(hours=(n - 1 - i) * 30 * 24 // n + 2)
        listing = Listing(
            workspace_id=ws_id, ref=access.unique_code(Listing, "ref", lambda: "D-" + access.random_code(5)),
            owner_id=owner.id, energy_type=row["energy_type"], region=row["region"],
            state=(row.get("state") or None), delivery_point=((row.get("delivery_point") or "")[:80] or None),
            quantity=quantity, quantity_unit=unit, shape=row.get("shape") or "", start_date=_start_date(row, i),
            term_months=parse_int(row["term_months"], min=1, field="term_months"), price=price,
            price_type=row.get("price_type") or "negotiable", total_value=_total(quantity, unit, price),
            details=row.get("details") or None, status="active", is_sample=True, created_at=created)
        db.session.add(listing)
        made.append(listing)
    db.session.flush()
    return made, len(made)


# --- rooms ---------------------------------------------------------------------------------------
def _play(room: Room, listing: Listing, script, start, sides: dict) -> list:
    """Add the script's messages to `room` from `start`, one step every few hours. Returns the
    message times (one per step)."""
    t = start
    times = []

    def label(side):  # the anonymous room label, as views/rooms.py writes it ("Buyer K7F2")
        return f"{side.title()} {sides[side].handle}"

    proposals = []
    for step in script:
        kind = step[0]
        sender, body, system = None, None, True
        if kind == "propose":
            proposal = _propose(room, listing, sides[step[1]], step[1], step[2], t, proposals)
            db.session.add(Message(workspace_id=room.workspace_id, room_id=room.id, sender_id=proposal.author_id,
                                   kind="proposal", proposal_id=proposal.id, created_at=t,
                                   body=f"{'Proposal' if proposal.seq == 1 else 'Counterproposal'} {proposal.seq}"))
            if room.stage == "inquiry":
                room.stage = "negotiating"
            times.append(t)
            t += _STEP
            continue
        if kind == "accept":
            proposal = proposals[-1]
            proposal.status, proposal.responded_by_id, proposal.responded_at = "accepted", sides[step[1]].id, t
            body = _ACCEPTED.format(name=label(step[1]), seq=proposal.seq)
        elif kind == "interest":
            body = _INTEREST.format(name=label("buyer"), ref=listing.ref)
        elif kind == "reveal":
            body = _AGREED.format(name=label(step[1]))
            setattr(room, f"{step[1]}_reveal_at", t)
        elif kind == "both":
            body = BOTH_REVEALED
            if room.stage in ("inquiry", "negotiating"):
                room.stage = "revealed"
        elif kind == "move":
            stage, side = step[1], step[2]
            body = _MOVE_TEXT[stage].format(name=label(side))
            room.stage = stage
            if stage in _LISTING_STATUS_AFTER:
                listing.status = _LISTING_STATUS_AFTER[stage]
                listing.updated_at = t
        else:
            sender, body, system = sides[kind], step[1], False
            if kind == "seller" and room.stage == "inquiry":
                room.stage = "negotiating"
        db.session.add(Message(workspace_id=room.workspace_id, room_id=room.id, sender_id=sender.id if sender else None,
                               kind="system" if system else "text", body=body, created_at=t))
        times.append(t)
        t += _STEP
    room.last_message_at = times[-1] if times else start
    room.updated_at = room.last_message_at
    return times


def _posted_before(listing: Listing, when) -> None:
    """Keep the story in order: a deal is posted at least half a day before anyone acts on it."""
    if listing.created_at > when - dt.timedelta(hours=12):
        listing.created_at = when - dt.timedelta(hours=12)


def _pick(listings, match, buyer, used) -> Listing | None:
    for listing in listings:
        if listing.id not in used and listing.owner_id != buyer.id and _matches(listing, match):
            return listing
    return None


def _room_exists(listing, buyer) -> bool:
    return db.session.execute(
        db.select(Room.id).where(Room.workspace_id == listing.workspace_id, Room.listing_id == listing.id,
                                 Room.buyer_id == buyer.id)).first() is not None


def ensure_rooms(members: dict, listings: list, now) -> tuple[int, int]:
    """Deal rooms between sample buyers and sellers, at every stage. Returns (rooms, messages) added."""
    rooms = msgs = 0
    used: set[int] = set()
    for spec in ROOMS:
        buyer = members[spec["buyer"]]
        listing = _pick(listings, spec["match"], buyer, used)
        if listing is None:
            continue
        used.add(listing.id)
        if _room_exists(listing, buyer):
            continue
        start = now - dt.timedelta(days=spec["days_ago"])
        _posted_before(listing, start)
        room = Room(workspace_id=listing.workspace_id, listing_id=listing.id, buyer_id=buyer.id,
                    seller_id=listing.owner_id, stage="inquiry", created_at=start)
        db.session.add(room)
        db.session.flush()
        sides = {"buyer": buyer, "seller": db.session.get(Member, listing.owner_id)}
        msgs += len(_play(room, listing, spec["script"], start, sides))
        rooms += 1
    db.session.flush()
    return rooms, msgs


# --- the primary broker ----------------------------------------------------------------------------
def find_broker(phone) -> Member:
    """The existing active, real member with `phone`, or SeedError."""
    phone_e164 = access.normalize_phone(phone)
    if phone_e164 is None:
        raise SeedError("That is not a valid mobile number, so nothing was added.")
    member = services.find_member_by_phone(phone_e164)
    if member is None:
        raise SeedError("No member has that mobile number, so nothing was added. Create the broker first "
                        "(flask brokerage make-manager) or leave the number blank.")
    if not member.is_active_member:
        raise SeedError("That member is disabled, so nothing was added. Enable them first or leave it blank.")
    if member.is_sample:
        raise SeedError("That number belongs to a sample member. Enter a real broker's number or leave it blank.")
    return member


def _ensure_contact(broker, name, phone, company, notes, now) -> int:
    have = db.session.execute(
        db.select(Contact.id).where(Contact.workspace_id == broker.workspace_id, Contact.owner_id == broker.id,
                                    Contact.phone_e164 == phone)).first()
    if have:
        return 0
    db.session.add(Contact(workspace_id=broker.workspace_id, owner_id=broker.id, name=name[:120], phone_e164=phone,
                           company=(company or None), notes=notes, is_sample=True, created_at=now))
    return 1


def _contact_for(broker, member):
    return db.session.execute(
        db.select(Contact).where(Contact.workspace_id == broker.workspace_id, Contact.owner_id == broker.id,
                                 Contact.phone_e164 == member.phone_e164)).scalar()


def seed_broker(broker: Member, members: dict, listings: list, now) -> dict:
    """The broker's sample contacts, shares to two sample buyers, two broker rooms and four direct
    text threads (two with an unread last text). Each piece is skipped when it already exists."""
    counts = _counts()
    contact_time = now - dt.timedelta(days=20)
    for key, notes in BROKER_MEMBER_CONTACTS:
        m = members[key]
        counts["contacts"] += _ensure_contact(broker, m.display_name, m.phone_e164, m.company, notes, contact_time)
    for name, company, phone, notes in BROKER_OTHER_CONTACTS:
        counts["contacts"] += _ensure_contact(broker, name, phone, company, notes, contact_time)
    db.session.flush()

    used: set[int] = set()
    for spec in BROKER_ROOMS:
        buyer = members[spec["buyer"]]
        listing = _pick(listings, spec["match"], buyer, used)
        if listing is None or listing.owner_id == broker.id:
            continue
        used.add(listing.id)
        start = now - dt.timedelta(days=spec["days_ago"])
        _posted_before(listing, start - dt.timedelta(hours=6))
        shared = db.session.execute(
            db.select(Share.id).where(Share.workspace_id == broker.workspace_id, Share.listing_id == listing.id,
                                      Share.from_id == broker.id, Share.to_member_id == buyer.id)).first()
        if not shared:
            contact = _contact_for(broker, buyer)
            db.session.add(Share(workspace_id=broker.workspace_id, listing_id=listing.id, from_id=broker.id,
                                 contact_id=contact.id if contact else None, to_member_id=buyer.id,
                                 note=spec["note"], created_at=start - dt.timedelta(hours=6),
                                 seen_at=start - dt.timedelta(hours=1)))
            counts["shares"] += 1
        if _room_exists(listing, buyer):
            continue
        room = Room(workspace_id=listing.workspace_id, listing_id=listing.id, buyer_id=buyer.id,
                    seller_id=listing.owner_id, broker_id=broker.id, stage="inquiry", created_at=start)
        db.session.add(room)
        db.session.flush()
        sides = {"buyer": buyer, "seller": db.session.get(Member, listing.owner_id), "broker": broker}
        times = _play(room, listing, spec["script"], start, sides)
        read_at = times[-1] if spec["read_upto"] is None else times[spec["read_upto"]]
        db.session.add(RoomRead(workspace_id=room.workspace_id, room_id=room.id, member_id=broker.id,
                                last_read_at=read_at))
        counts["rooms"] += 1
        counts["messages"] += len(times)

    for spec in BROKER_THREADS:
        other = members[spec["member"]]
        thread = queries.thread_between(broker, other)
        if thread is not None and db.session.execute(
                db.select(ThreadMessage.id).where(ThreadMessage.thread_id == thread.id).limit(1)).first():
            continue
        texts = spec["texts"]
        end = now - dt.timedelta(hours=spec["ends_hours_ago"])
        start = end - dt.timedelta(days=spec["days"])
        gap = (end - start) / max(1, len(texts) - 1)
        times = [start + gap * i for i in range(len(texts) - 1)] + [end]
        if thread is None:
            a, b = Thread.ordered(broker.id, other.id)
            thread = Thread(workspace_id=broker.workspace_id, member_a_id=a, member_b_id=b,
                            created_by_id=other.id if texts[0][0] == "them" else broker.id, created_at=start)
            db.session.add(thread)
            db.session.flush()
            counts["threads"] += 1
        last_mine = start
        for when, (who, body) in zip(times, texts, strict=True):
            sender = broker if who == "me" else other
            if sender is broker:
                last_mine = when
            db.session.add(ThreadMessage(workspace_id=thread.workspace_id, thread_id=thread.id, sender_id=sender.id,
                                         body=body, created_at=when))
            counts["texts"] += 1
        thread.last_message_at = end
        thread.mark_read(other, end)
        thread.mark_read(broker, last_mine if spec["unread"] else end)
    db.session.flush()
    return counts


# --- everything ------------------------------------------------------------------------------------
def seed_market(broker_phone=None, now=None) -> dict:
    """Load the sample market. Idempotent: a second run adds nothing. With `broker_phone`, the phone
    of an existing active member, that member also gets a sample book. Checks the broker before
    writing anything. Returns counts of what was added; the caller commits."""
    now = now or utcnow()
    broker = find_broker(broker_phone) if (broker_phone or "").strip() else None
    counts = _counts()
    ws_id = access.workspace_id(create=True)
    counts["refs"] = load_refs(ws_id)
    members, counts["members"] = ensure_members()
    listings, counts["listings"] = ensure_listings(members, now)
    counts["rooms"], counts["messages"] = ensure_rooms(members, listings, now)
    if broker is not None:
        for key, value in seed_broker(broker, members, listings, now).items():
            counts[key] += value
    return counts


def clear_samples() -> dict:
    """Delete every sample row and nothing else, children first. Uploaded files are never touched
    (document rows only). Returns counts per kind of row removed; the caller commits."""
    from platform_app.core.models import User
    from platform_app.core.models.alert import Notification
    from platform_app.core.models.workspace import Membership

    ws_id = access.workspace_id()
    counts = {}
    if ws_id is None:
        return counts

    def delete(name, stmt):
        n = db.session.execute(stmt.execution_options(synchronize_session="fetch")).rowcount or 0
        counts[name] = counts.get(name, 0) + n

    kept = {}
    counts["kept"] = kept
    people = set(sample_member_ids(ws_id))
    all_sample_listings = set(db.session.execute(
        db.select(Listing.id).where(Listing.workspace_id == ws_id,
                                    or_(Listing.is_sample.is_(True), Listing.owner_id.in_(people)))).scalars())
    # A room with any real member in it is real conversation: keep it, its listing (withdrawn) and
    # the sample members it needs (disabled). Everything else sample goes.
    kept_rooms = db.session.execute(db.select(Room).where(
        Room.workspace_id == ws_id, Room.listing_id.in_(all_sample_listings),
        or_(Room.buyer_id.not_in(people), Room.seller_id.not_in(people)))).scalars().all()
    kept_listing_ids = {r.listing_id for r in kept_rooms}
    keep_people = {i for r in kept_rooms for i in r.party_ids() if i in people}
    keep_people |= set(db.session.execute(
        db.select(Listing.owner_id).where(Listing.id.in_(kept_listing_ids))).scalars())
    if kept_listing_ids:
        from platform_app.apps.brokerage.models.proposal import Proposal
        db.session.execute(db.update(Proposal).where(
            Proposal.workspace_id == ws_id, Proposal.room_id.in_({r.id for r in kept_rooms}), Proposal.status == "open",
            Proposal.author_id.in_(keep_people)).values(status="withdrawn", responded_by_id=Proposal.author_id,
                                                        responded_at=utcnow())
            .execution_options(synchronize_session=False))
        db.session.execute(db.update(Listing).where(Listing.id.in_(kept_listing_ids))
                           .values(status="withdrawn").execution_options(synchronize_session=False))
        db.session.execute(db.update(Member).where(Member.id.in_(keep_people))
                           .values(status="disabled").execution_options(synchronize_session=False))
        kept["listings with a real member's deal room (withdrawn)"] = len(kept_listing_ids)
        kept["sample members in those rooms (paused)"] = len(keep_people)
    people = list(people - keep_people)
    user_ids = list(db.session.execute(db.select(Member.user_id).where(Member.id.in_(people))).scalars())
    listing_ids = list(all_sample_listings - kept_listing_ids)
    contact_ids = list(db.session.execute(
        db.select(Contact.id).where(Contact.workspace_id == ws_id,
                                    or_(Contact.is_sample.is_(True), Contact.owner_id.in_(people)))).scalars())
    thread_ids = list(db.session.execute(
        db.select(Thread.id).where(Thread.workspace_id == ws_id, or_(
            Thread.member_a_id.in_(people), Thread.member_b_id.in_(people), Thread.created_by_id.in_(people)))
    ).scalars())
    room_ids = list(db.session.execute(
        db.select(Room.id).where(Room.workspace_id == ws_id, or_(
            Room.listing_id.in_(listing_ids), Room.buyer_id.in_(people), Room.seller_id.in_(people),
            Room.broker_id.in_(people)))).scalars())

    delete("texts", db.delete(ThreadMessage).where(ThreadMessage.workspace_id == ws_id, or_(
        ThreadMessage.thread_id.in_(thread_ids), ThreadMessage.sender_id.in_(people))))
    delete("threads", db.delete(Thread).where(Thread.id.in_(thread_ids)))
    delete("room reads", db.delete(RoomRead).where(RoomRead.workspace_id == ws_id, or_(
        RoomRead.room_id.in_(room_ids), RoomRead.member_id.in_(people))))
    delete("messages", db.delete(Message).where(Message.workspace_id == ws_id, or_(
        Message.room_id.in_(room_ids), Message.sender_id.in_(people))))
    delete("documents", db.delete(Document).where(Document.workspace_id == ws_id, or_(
        Document.room_id.in_(room_ids), Document.uploader_id.in_(people))))
    from platform_app.apps.brokerage.models.proposal import Proposal
    delete("proposals", db.delete(Proposal).where(Proposal.workspace_id == ws_id, or_(
        Proposal.room_id.in_(room_ids), Proposal.author_id.in_(people), Proposal.responded_by_id.in_(people))))
    delete("rooms", db.delete(Room).where(Room.id.in_(room_ids)))

    invite_ids = list(db.session.execute(
        db.select(BrkInvite.id).where(BrkInvite.workspace_id == ws_id, or_(
            BrkInvite.created_by_id.in_(people), BrkInvite.member_id.in_(people),
            BrkInvite.listing_id.in_(listing_ids)))).scalars())
    delete("shares", db.delete(Share).where(Share.workspace_id == ws_id, or_(
        Share.listing_id.in_(listing_ids), Share.from_id.in_(people), Share.to_member_id.in_(people))))
    # A real share that pointed at a sample contact or a removed invite keeps its row.
    db.session.execute(db.update(Share).where(Share.workspace_id == ws_id, Share.contact_id.in_(contact_ids))
                       .values(contact_id=None).execution_options(synchronize_session=False))
    db.session.execute(db.update(Share).where(Share.workspace_id == ws_id, Share.invite_id.in_(invite_ids))
                       .values(invite_id=None).execution_options(synchronize_session=False))
    delete("invites", db.delete(BrkInvite).where(BrkInvite.id.in_(invite_ids)))
    delete("listings", db.delete(Listing).where(Listing.id.in_(listing_ids)))
    delete("contacts", db.delete(Contact).where(Contact.id.in_(contact_ids)))
    delete("reference prices", db.delete(MarketRef).where(MarketRef.workspace_id == ws_id,
                                                          MarketRef.is_sample.is_(True)))

    db.session.execute(db.update(Member).where(Member.workspace_id == ws_id, Member.invited_by_id.in_(people))
                       .values(invited_by_id=None).execution_options(synchronize_session=False))
    delete("notifications", db.delete(Notification).where(Notification.user_id.in_(user_ids)))
    delete("memberships", db.delete(Membership).where(Membership.user_id.in_(user_ids)))
    delete("members", db.delete(Member).where(Member.id.in_(people)))
    delete("users", db.delete(User).where(User.id.in_(user_ids)))
    db.session.expire_all()
    return counts
