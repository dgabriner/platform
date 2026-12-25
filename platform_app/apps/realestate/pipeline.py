"""Acquisition pipeline stages, separate from a listing's market status.

Legacy shortlist values (`new`, `watching`, `visited`, `passed`) stay valid so existing
imports, APIs and tests keep working. New work uses the longer acquisition stages.
`listing_status` remains the public market status (active, pending, sold, off_market).
"""

LEGACY_STATUSES = ("new", "watching", "visited", "passed")

PIPELINE_STAGES = (
    "discovered",
    "researching",
    "shortlisted",
    "contacted",
    "visit_scheduled",
    "visited",
    "offer_submitted",
    "counteroffer",
    "under_contract",
    "due_diligence",
    "closed",
    "passed",
)

# Acquisition order for the workbench. Legacy values sit next to the stage they map to.
STATUSES = (
    "discovered",
    "new",
    "researching",
    "watching",
    "shortlisted",
    "contacted",
    "visit_scheduled",
    "visited",
    "offer_submitted",
    "counteroffer",
    "under_contract",
    "due_diligence",
    "closed",
    "passed",
)

STATUS_LABELS = {
    "new": "New (legacy)",
    "watching": "Watching (legacy)",
    "discovered": "Discovered",
    "researching": "Researching",
    "shortlisted": "Shortlisted",
    "contacted": "Contacted",
    "visit_scheduled": "Visit scheduled",
    "visited": "Visited",
    "offer_submitted": "Offer submitted",
    "counteroffer": "Counteroffer",
    "under_contract": "Under contract",
    "due_diligence": "Due diligence",
    "closed": "Closed",
    "passed": "Passed",
}

# Closed and passed leave the active shortlist. Legacy `passed` stays off, as before.
OFF_SHORTLIST = frozenset({"passed", "closed"})

STATUS_ALIASES = {
    "new": "new",
    "watching": "watching",
    "watch": "watching",
    "watchlist": "watching",
    "visited": "visited",
    "toured": "visited",
    "passed": "passed",
    "pass": "passed",
    "rejected": "passed",
    "discovered": "discovered",
    "researching": "researching",
    "research": "researching",
    "shortlisted": "shortlisted",
    "shortlist": "shortlisted",
    "contacted": "contacted",
    "visit scheduled": "visit_scheduled",
    "offer submitted": "offer_submitted",
    "offer": "offer_submitted",
    "counteroffer": "counteroffer",
    "counter offer": "counteroffer",
    "under contract": "under_contract",
    "due diligence": "due_diligence",
    "closed": "closed",
}

DRIVE_METHODS = ("straight_line", "approximate", "verified_route")
DRIVE_METHOD_LABELS = {
    "straight_line": "Straight-line distance",
    "approximate": "Approximate travel time",
    "verified_route": "Verified routing result",
}

FACT_KINDS = ("verified", "owner_statement", "estimate", "assumption", "unknown")
FACT_KIND_LABELS = {
    "verified": "Verified fact",
    "owner_statement": "Owner statement",
    "estimate": "Estimate",
    "assumption": "Assumption",
    "unknown": "Unknown",
}

FINANCING_KINDS = ("cash", "conventional", "seller", "ag_loan")
FINANCING_LABELS = {
    "cash": "Cash purchase",
    "conventional": "Conventional financing",
    "seller": "Seller financing",
    "ag_loan": "Agricultural loan",
}


def status_label(status: str | None) -> str:
    if not status:
        return "unknown"
    return STATUS_LABELS.get(status, status.replace("_", " "))


def on_shortlist(status: str | None) -> bool:
    return (status or "") not in OFF_SHORTLIST


def normalize_status(raw: str | None) -> str | None:
    """Canonical status, or None when the value is empty. Raises ValueError if unknown."""
    if raw is None:
        return None
    text = " ".join(str(raw).strip().lower().replace("-", " ").replace("_", " ").split())
    if not text:
        return None
    underscored = text.replace(" ", "_")
    if underscored in STATUSES:
        return underscored
    mapped = STATUS_ALIASES.get(text)
    if mapped:
        return mapped
    raise ValueError(f"invalid status {raw!r}")
