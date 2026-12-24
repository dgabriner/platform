"""`flask brokerage ...` commands (blueprint CLI group; present while the app is enabled).

    flask brokerage make-manager      prompts for phone, name and PIN (hidden); creates the member
                                      or promotes an existing one. Nothing lands in shell history.
    flask brokerage sample-deals --yes   adds a few clearly labeled sample listings
"""
import datetime as dt
import secrets

import click

from platform_app.apps.brokerage import access, services
from platform_app.apps.brokerage.views import bp
from platform_app.core.extensions import db

bp.cli.short_help = "Anonymous Brokerage: managers and sample deals."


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
