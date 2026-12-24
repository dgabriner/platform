"""Demo suppliers, quotes, consumption, mill profile, and a morning watchlist.

All rows are labeled example. Numbers are a worked bakery case, not live invoices.
"""
from datetime import date

from platform_app.core.example import register_seed_texts
from platform_app.core.extensions import db

NOTE = "Example procurement row from flask seed. Not a live supplier quote."
register_seed_texts(NOTE)


def seed_procurement(ws) -> None:
    from platform_app.apps.commodities.bls_retail_seed import ensure_bls_retail_demo
    from platform_app.apps.commodities.models.commodity import Commodity
    from platform_app.apps.commodities.models.consumption import Consumption
    from platform_app.apps.commodities.models.mill_profile import MillProfile
    from platform_app.apps.commodities.models.supplier import Supplier, SupplierQuote
    from platform_app.apps.commodities.models.watch_list import WatchList, WatchListItem
    from platform_app.apps.commodities.sources import AUTHENTIC_SOURCES

    series_rows = {s.meta.get("bls_id"): s for s in ensure_bls_retail_demo(commit=False)}
    db.session.flush()
    commodities = {
        c.name: c for c in db.session.execute(
            db.select(Commodity).filter_by(workspace_id=ws.id)).scalars()
    }
    for name, commodity in commodities.items():
        if commodity.price_basis:
            continue
        commodity.currency = commodity.currency or "USD"
        if "(fake)" in name and "retail US city average" not in name:
            commodity.price_basis = "example"
            commodity.frequency = commodity.frequency or "daily"
            commodity.lineage_note = commodity.lineage_note or (
                "Demo chart uses a fake series. Catalog Pink Sheet keys may still be placeholders."
            )
        authentic = AUTHENTIC_SOURCES.get(name)
        if authentic:
            commodity.lineage_note = authentic["note"]

    retail_names = (
        ("Example Flour, retail US city average (fake)", "grains", "lb", "APU0000701111"),
        ("Example Butter, retail US city average (fake)", "dairy", "lb", "APU0000FS1101"),
        ("Example Milk, retail US city average (fake)", "dairy", "gal", "APU0000709112"),
        ("Example Eggs, retail US city average (fake)", "proteins", "dozen", "APU0000708111"),
        ("Example Sugar, retail US city average (fake)", "sweeteners", "lb", "APU0000715211"),
        ("Example Coffee, retail US city average (fake)", "softs", "lb", "APU0000717311"),
        ("Example Electricity, retail US city average (fake)", "energy", "kwh", "APU000072610"),
    )
    for name, category, unit, ext in retail_names:
        if name in commodities:
            continue
        series = series_rows.get(ext)
        row = Commodity(
            workspace_id=ws.id, name=name, category=category, unit=unit,
            series_source="bls", series_key=ext, series_id=series.id if series else None,
            watching=True, price_basis="example", currency="USD", frequency="monthly",
            display_unit=unit, notes=NOTE,
            lineage_note="BLS retail city average from a recorded fixture. Not a wholesale invoice.",
        )
        db.session.add(row)
        commodities[name] = row
    db.session.flush()

    if db.session.execute(db.select(WatchList.id).filter_by(workspace_id=ws.id).limit(1)).first() is None:
        morning = WatchList(workspace_id=ws.id, name="Morning bakery", notes=NOTE)
        db.session.add(morning)
        db.session.flush()
        for name in (
            "Example Flour (fake)", "Example Butter (fake)", "Example Eggs (fake)",
            "Example Wheat (fake)", "Example Flour, retail US city average (fake)",
            "Example Butter, retail US city average (fake)", "Example Electricity, retail US city average (fake)",
        ):
            commodity = commodities.get(name)
            if commodity is not None:
                db.session.add(WatchListItem(
                    workspace_id=ws.id, watch_list_id=morning.id, commodity_id=commodity.id))

    if db.session.execute(db.select(Supplier.id).filter_by(workspace_id=ws.id).limit(1)).first() is None:
        mill = Supplier(workspace_id=ws.id, name="Example Mill Co", contact="orders@example.test",
                        lead_time_days=7, min_order_note="10 bags", notes=NOTE)
        dairy = Supplier(workspace_id=ws.id, name="Example Dairy Direct", contact="dairy@example.test",
                         lead_time_days=3, min_order_note="1 case", notes=NOTE)
        cash = Supplier(workspace_id=ws.id, name="Example Cash and Carry", contact="counter@example.test",
                        lead_time_days=0, min_order_note="none", notes=NOTE)
        db.session.add_all([mill, dairy, cash])
        db.session.flush()
        flour = commodities.get("Example Flour, retail US city average (fake)") or commodities.get(
            "Example Flour (fake)")
        butter = commodities.get("Example Butter, retail US city average (fake)") or commodities.get(
            "Example Butter (fake)")
        eggs = commodities.get("Example Eggs, retail US city average (fake)") or commodities.get(
            "Example Eggs (fake)")
        wheat = commodities.get("Example Wheat (fake)")
        quoted = date(2026, 12, 1)
        quotes = []
        if flour is not None:
            quotes.extend([
                SupplierQuote(workspace_id=ws.id, supplier_id=mill.id, commodity_id=flour.id,
                              quoted_on=quoted, package_qty=50, package_unit="lb",
                              package_price=22.0, freight=4.0, currency="USD", notes=NOTE),
                SupplierQuote(workspace_id=ws.id, supplier_id=cash.id, commodity_id=flour.id,
                              quoted_on=quoted, package_qty=5, package_unit="lb",
                              package_price=4.25, freight=0.0, currency="USD", notes=NOTE),
            ])
        if butter is not None:
            quotes.append(SupplierQuote(
                workspace_id=ws.id, supplier_id=dairy.id, commodity_id=butter.id,
                quoted_on=quoted, package_qty=36, package_unit="lb",
                package_price=108.0, freight=6.0, currency="USD", notes=NOTE))
        if eggs is not None:
            quotes.append(SupplierQuote(
                workspace_id=ws.id, supplier_id=dairy.id, commodity_id=eggs.id,
                quoted_on=quoted, package_qty=15, package_unit="dozen",
                package_price=36.0, freight=3.0, currency="USD", notes=NOTE))
        if wheat is not None:
            quotes.append(SupplierQuote(
                workspace_id=ws.id, supplier_id=mill.id, commodity_id=wheat.id,
                quoted_on=quoted, package_qty=60, package_unit="lb",
                package_price=18.0, freight=5.0, currency="USD", notes=NOTE))
        db.session.add_all(quotes)

    if db.session.execute(db.select(Consumption.id).filter_by(workspace_id=ws.id).limit(1)).first() is None:
        defaults = (
            ("Example Flour (fake)", 800.0, "lb", 250.0, 14),
            ("Example Butter (fake)", 120.0, "lb", 40.0, 10),
            ("Example Eggs (fake)", 90.0, "dozen", 20.0, 7),
            ("Example Wheat (fake)", 1100.0, "lb", 400.0, 21),
        )
        for name, monthly, unit, inventory, every in defaults:
            commodity = commodities.get(name)
            if commodity is None:
                continue
            db.session.add(Consumption(
                workspace_id=ws.id, commodity_id=commodity.id, monthly_qty=monthly, unit=unit,
                inventory_qty=inventory, purchase_every_days=every, notes=NOTE))

    if db.session.execute(db.select(MillProfile.id).filter_by(workspace_id=ws.id).limit(1)).first() is None:
        db.session.add(MillProfile(
            workspace_id=ws.id, flour_lb_month=800.0, extraction_rate=0.75,
            throughput_lb_hour=40.0, equipment_cost=8000.0, equipment_life_lb=200000.0,
            kwh_per_flour_lb=0.08, labor_hours_per_flour_lb=0.02, labor_rate=22.0,
            maintenance_per_flour_lb=0.03, transport_per_wheat_lb=0.04,
            wheat_price_per_lb=0.38, flour_price_per_lb=0.52, electricity_price_per_kwh=0.18,
            notes=NOTE,
        ))
