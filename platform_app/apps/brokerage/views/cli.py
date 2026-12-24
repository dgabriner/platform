"""`flask brokerage ...` commands (blueprint CLI group; present while the app is enabled).

    flask brokerage make-manager      prompts for phone, name and PIN (hidden); creates the member
                                      or promotes an existing one. Nothing lands in shell history.
    flask brokerage sample-deals --yes   adds a few clearly labeled sample listings
    flask brokerage seed-market --yes    loads the sample market (market_seed.py): reference prices,
                                      fictional members, sample listings and deal rooms; asks for the
                                      primary broker's mobile (blank to skip) to give them a sample book
    flask brokerage seed-market --yes --refresh-refs   reloads only the reference prices
    flask brokerage clear-samples --yes  removes every sample row and nothing else
"""
import datetime as dt
import secrets

import click

from platform_app.apps.brokerage import access, services
from platform_app.apps.brokerage.views import bp
from platform_app.core.extensions import db

bp.cli.short_help = "Anonymous Brokerage: managers, sample deals and the sample market."


@bp.cli.command("make-manager")
@click.option("--role", type=click.Choice(["seller", "buyer", "broker"]), default="broker", show_default=True,
              help="Role for a new member (an existing member keeps theirs).")
def make_manager(role):
    """Create a manager (or promote an existing member) from prompted values."""
    phone = access.normalize_phone(click.prompt("Mobile number"))
    if phone is None:
        raise click.ClickException("That is not a valid mobile number.")
    member = services.find_member_by_phone(phone)
    if member is not None:
        member.is_manager = True
        member.status = "active"
        services.unlock(member)
        if click.confirm("Set a new PIN too?", default=False):
            pin = click.prompt("New PIN", hide_input=True, confirmation_prompt=True)
            try:
                services.set_pin(member, pin)
            except ValueError as exc:
                raise click.ClickException(str(exc)) from None
        db.session.commit()
        click.echo(f"{member.public_label} is now a manager.")
        return
    name = click.prompt("Name")
    pin = click.prompt("PIN (4 to 6 digits)", hide_input=True, confirmation_prompt=True)
    try:
        member = services.create_member(phone=phone, pin=pin, name=name, role=role, is_manager=True)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from None
    db.session.commit()
    click.echo(f"Created manager {member.public_label}. Sign in at /brokerage/login with that phone and PIN.")


SAMPLE_PHONE = "+12025550100"  # 555-01xx numbers are reserved for fiction


@bp.cli.command("sample-deals")
@click.option("--yes", is_flag=True, help="Required: confirms you want sample rows on this database.")
def sample_deals(yes):
    """Add six SAMPLE listings owned by a sample seller (idempotent)."""
    from platform_app.apps.brokerage.models.listing import Listing
    if not yes:
        raise click.ClickException("Refusing without --yes (adds sample rows, labeled Sample).")
    seller = services.find_member_by_phone(SAMPLE_PHONE)
    if seller is None:
        pin = next(p for p in (f"{secrets.randbelow(10**6):06d}" for _ in range(100)) if not access.pin_problem(p))
        seller = services.create_member(phone=SAMPLE_PHONE, pin=pin, name="Sample Seller",
                                        role="seller", company="Sample Energy Co")
        seller.status = "disabled"  # nobody signs in as the sample seller
        seller.is_sample = True     # so clear-samples removes it with its listings
    ws_id = seller.workspace_id
    if db.session.execute(db.select(Listing.id).filter_by(workspace_id=ws_id, is_sample=True)).first():
        click.echo("Sample deals already exist; nothing added.")
        return
    first = (dt.date.today().replace(day=1) + dt.timedelta(days=40)).replace(day=1)
    rows = [
        ("power", "ERCOT", "TX", "ERCOT North Hub", 175200, "MWh", "baseload", 24, 52.5, "fixed"),
        ("renewable_ppa", "CAISO", "CA", "SP15", 438000, "MWh", "as_generated", 120, 38.0, "fixed"),
        ("natural_gas", "SOUTHEAST", "LA", "Henry Hub", 3650000, "MMBtu", "baseload", 12, None, "index"),
        ("recs", "PJM", "PA", "", 50000, "REC", "", 36, 4.25, "fixed"),
        ("power", "MISO", "IL", "Illinois Hub", 87600, "MWh", "peak", 12, None, "negotiable"),
        ("carbon", "OTHER", "", "", 100000, "tCO2e", "", 60, 12.0, "fixed"),
    ]
    for i, (etype, region, state, point, qty, unit, shape, term, price, ptype) in enumerate(rows):
        start = (first + dt.timedelta(days=31 * i)).replace(day=1)
        db.session.add(Listing(
            workspace_id=ws_id, ref=access.unique_code(Listing, "ref", lambda: "D-" + access.random_code(5)),
            owner_id=seller.id, energy_type=etype, region=region, state=state or None,
            delivery_point=point or None, quantity=qty, quantity_unit=unit, shape=shape, start_date=start,
            term_months=term, price=price, price_type=ptype,
            total_value=round(qty * price, 2) if price else None,
            details="Sample listing for trying the prototype. Not a real offer.", is_sample=True))
    db.session.commit()
    click.echo(f"Added {len(rows)} sample deals.")


@bp.cli.command("seed-market")
@click.option("--yes", is_flag=True, help="Required: confirms you want sample rows on this database.")
@click.option("--refresh-refs", is_flag=True, help="Only reload the reference prices from seed_data.INDICATORS.")
@click.option("--broker-phone", default=None, help="Primary broker's mobile (skips the prompt; blank skips the broker).")
def seed_market_cmd(yes, refresh_refs, broker_phone):
    """Load the sample market: reference prices, fictional members, sample listings and deal rooms
    (idempotent). Asks for the primary broker's mobile to add their sample contacts, shares, rooms and texts."""
    from platform_app.apps.brokerage import market_seed as seed
    if not yes:
        raise click.ClickException("Refusing without --yes (adds sample rows, labeled Sample).")
    if refresh_refs:
        removed, added = seed.refresh_refs()
        db.session.commit()
        click.echo(f"Reference prices reloaded: {removed} removed, {added} added.")
        return
    if broker_phone is None:
        broker_phone = click.prompt("Primary broker mobile (blank to skip)", default="", show_default=False)
    try:
        counts = seed.seed_market(broker_phone=broker_phone)
    except ValueError as exc:  # seed.SeedError and bad input
        db.session.rollback()
        raise click.ClickException(str(exc)) from None
    db.session.commit()
    if not any(counts.values()):
        click.echo("Sample market already loaded; nothing added.")
        return
    click.echo("Added " + ", ".join(f"{n} {name}" for name, n in counts.items() if n) + ".")


@bp.cli.command("clear-samples")
@click.option("--yes", is_flag=True, help="Required: confirms you want every sample row deleted.")
def clear_samples_cmd(yes):
    """Delete every sample row (members, listings, rooms, contacts, texts, reference prices) and
    nothing else. Uploaded files are never touched."""
    from platform_app.apps.brokerage import market_seed as seed
    if not yes:
        raise click.ClickException("Refusing without --yes (deletes every sample row).")
    counts = seed.clear_samples()
    kept = counts.pop("kept", {}) or {}
    db.session.commit()
    removed = ", ".join(f"{n} {name}" for name, n in counts.items() if n)
    click.echo(f"Removed {removed}." if removed else "No sample rows found; nothing removed.")
    if any(kept.values()):
        click.echo("Kept " + ", ".join(f"{n} {name}" for name, n in kept.items() if n) + ".")
