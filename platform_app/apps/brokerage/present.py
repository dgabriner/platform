"""How market figures read on screen: unit prices with the right unit and precision.

Listings store one `quantity_unit` and no separate price unit, so the price unit is implied:
energy and certificates are priced per unit of quantity. For MW-sized listings the sell form
tells the seller the convention (power and PPAs per MWh; storage, capacity and other products
per MW-month), and the sample market follows it. Gas prices keep three decimals,
everything else two. Nothing here invents a figure: a listing without a price shows its
pricing basis instead, and a notional shows only where quantity times price is a value.
"""
PRICE_DECIMALS = {"MMBtu": 3, "Dth": 3}
MW_PER_MWH_TYPES = ("power", "renewable_ppa")
MW_PER_MONTH_TYPES = ("storage", "other")  # capacity (UCAP, RA) is listed as storage or other
VOLUME_UNITS = ("MWh", "MMBtu", "Dth", "REC", "tCO2e")  # units where quantity x unit price is a contract value


def price_unit(listing) -> str:
    """The unit a listing's price is quoted in, for example "MWh", "REC" or "MW-month"."""
    unit = listing.quantity_unit or ""
    if unit == "MW":
        if listing.energy_type in MW_PER_MWH_TYPES:
            return "MWh"
        if listing.energy_type in MW_PER_MONTH_TYPES:
            return "MW-month"
    return unit


def notional(listing):
    """The contract value to show as a notional, or None.

    Only for volume units (MWh, MMBtu, Dth, REC, tCO2e) at a fixed price: a MW capacity times a
    $/MWh or $/MW-month rate is not a value, and an index price is often only the adder.
    """
    if listing.total_value is None or listing.price_type != "fixed" or listing.quantity_unit not in VOLUME_UNITS:
        return None
    return listing.total_value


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
