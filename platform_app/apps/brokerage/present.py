"""How market figures read on screen: unit prices with the right unit and precision.

Listings store one `quantity_unit` and no separate price unit, so the price unit is implied:
energy and certificates are priced per unit of quantity, and MW-sized listings follow the
convention the sample market and the market page already use (power and PPAs in $/MWh,
storage and capacity in $/MW-month). Gas prices keep three decimals, everything else two.
Nothing here invents a figure: a listing without a price shows its pricing basis instead.
"""
PRICE_DECIMALS = {"MMBtu": 3, "Dth": 3}
MW_PER_MONTH_TYPES = ("storage", "other")


def price_unit(listing) -> str:
    """The unit a listing's price is quoted in, for example "MWh", "REC" or "MW-month"."""
    unit = listing.quantity_unit or ""
    if unit == "MW":
        return "MW-month" if listing.energy_type in MW_PER_MONTH_TYPES else "MWh"
    return unit


def unit_price(listing) -> str:
    """$24.50, $3.045: the listed unit price with intentional precision; "" when unpriced."""
    if listing.price is None:
        return ""
    places = PRICE_DECIMALS.get(listing.quantity_unit, 2)
    return f"${listing.price:,.{places}f}"


def tenor(months) -> str:
    """24 mo, 10 yr: how a broker says a term."""
    if not months:
        return ""
    if months >= 24 and months % 12 == 0:
        return f"{months // 12} yr"
    return f"{months} mo"
