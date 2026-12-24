"""Property intelligence dossier: catalog, completeness, and due diligence questions.

A missing or unknown field never becomes a fabricated conclusion. It becomes a question.
Fact kinds: verified, owner_statement, estimate, assumption, unknown.
"""
from platform_app.apps.realestate.pipeline import FACT_KINDS

# Catalog order is the dossier order on the page.
DOSSIER_FIELDS = (
    ("listing_history", "Listing history", "What is the listing and price history from the tracker or your notes?"),
    ("ownership_history", "Ownership history", "Who owns the parcel today, and when did the last transfer record?"),
    ("apn", "APN", "What is the assessor parcel number, confirmed against the county record?"),
    ("parcel_boundaries", "Parcel boundaries", "Where are the parcel boundaries, and do they match the listing description?"),
    ("acreage", "Acreage", "What acreage does the county record show, versus the listing?"),
    ("zoning", "Zoning", "What is the zoning designation, and which ordinance applies?"),
    ("permitted_uses", "Permitted uses", "Which uses are permitted by right, and which need a permit?"),
    ("agricultural_potential", "Agricultural potential", "What crops, grazing or timber use is realistic on this soil and water?"),
    ("water_access", "Water access", "Is there a documented water source, district, or riparian right?"),
    ("wells", "Wells", "Are there wells, and what do completion reports say about depth and yield?"),
    ("irrigation", "Irrigation", "Is irrigation present, and what is the water allotment?"),
    ("septic", "Septic", "Is there a septic system, and when was it last inspected?"),
    ("sewer", "Sewer", "Is public sewer available at the parcel?"),
    ("electrical", "Electrical service", "What electrical service reaches the parcel, and at what amperage?"),
    ("internet", "Internet availability", "Which internet options actually serve this address?"),
    ("road_access", "Road access", "Is access from a public road, and is it year-round?"),
    ("easements", "Easements", "Which recorded easements cross or benefit the parcel?"),
    ("topography", "Topography", "What does the terrain look like on the ground and on a topo map?"),
    ("slope", "Slope", "What share of the parcel is too steep to build or farm?"),
    ("elevation", "Elevation", "What is the elevation range across the parcel?"),
    ("wildfire", "Wildfire hazard", "What fire hazard severity zone and local fire history apply?"),
    ("flood", "Flood hazard", "Is any part of the parcel in a FEMA flood zone?"),
    ("environmental_hazards", "Other environmental hazards", "Are there contamination, habitat, or geologic hazards to check?"),
    ("insurance", "Insurance availability", "Can the property be insured, and at what estimated annual cost?"),
    ("property_taxes", "Property taxes", "What is the current assessed value and annual tax bill?"),
    ("structures", "Existing structures", "Which structures exist, and what is their condition?"),
    ("improvements", "Potential improvements", "Which improvements are you considering, and what would they require?"),
    ("development_restrictions", "Development restrictions", "Which overlays, Williamson Act, or CC&Rs limit development?"),
)

FIELD_KEYS = tuple(k for k, _, _ in DOSSIER_FIELDS)
QUESTIONS = {k: q for k, _, q in DOSSIER_FIELDS}
LABELS = {k: lab for k, lab, _ in DOSSIER_FIELDS}


def _from_property(prop, key: str):
    """Listing-row fallbacks. These are estimates from the stored row, never verified GIS."""
    if key == "apn" and prop.apn:
        return prop.apn, "estimate", "property row", None
    if key == "acreage" and prop.acreage is not None:
        return str(prop.acreage), "estimate", "listed acreage, not parcel geometry", None
    if key == "listing_history" and prop.price is not None:
        return f"Listed price {prop.price:.0f}", "estimate", "property row", None
    return None, "unknown", None, None


def dossier_for(prop, facts=None) -> dict:
    """Build the structured dossier. `facts` is an optional iterable of DossierFact rows."""
    by_key = {f.field_key: f for f in (facts or [])}
    items = []
    questions = []
    filled = 0
    for key, label, question in DOSSIER_FIELDS:
        fact = by_key.get(key)
        if fact is not None:
            kind = fact.fact_kind if fact.fact_kind in FACT_KINDS else "unknown"
            value = fact.value_text
            source = fact.source
            as_of = fact.as_of
            notes = fact.notes
        else:
            value, kind, source, as_of = _from_property(prop, key)
            notes = None
        known = bool(value) and kind != "unknown"
        if known:
            filled += 1
        else:
            questions.append({"field": key, "label": label, "question": question})
        items.append({
            "field": key, "label": label, "value": value, "fact_kind": kind,
            "source": source, "as_of": as_of, "notes": notes, "known": known,
        })
    total = len(DOSSIER_FIELDS)
    return {
        "fields": items,
        "questions": questions,
        "filled": filled,
        "total": total,
        "completeness_pct": round(filled / total * 100.0, 1) if total else 0.0,
    }
