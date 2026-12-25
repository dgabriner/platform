"""Shared checks for opportunities: type, status, owner area, source URL, amount range.

No network. A source URL is stored and rendered only. It is never fetched.
Legacy kinds and statuses stay valid so existing forms, CSV imports and tests keep working.
"""
from platform_app.apps.opportunities.numbers import parse_amount
from platform_app.core.numbers import parse_finite, parse_int

# Legacy kinds first, then the expanded catalog. Order is the home-page group order.
KINDS = (
    "grant", "loan", "business", "land",
    "ag_grant", "business_financing", "incentive", "contract", "consulting",
    "employment", "partnership", "real_estate", "equipment", "acquisition",
    "tax_incentive", "research_funding",
)
LEGACY_KINDS = ("grant", "loan", "business", "land")
STATUSES = (
    "new", "researching", "applying", "passed", "won",
    "discovered", "screening", "qualified", "preparing", "submitted",
    "awaiting_decision", "awarded", "declined", "closed",
)
LEGACY_STATUSES = ("new", "researching", "applying", "passed", "won")
LIFECYCLE = (
    "discovered", "screening", "researching", "qualified", "preparing",
    "submitted", "awaiting_decision", "awarded", "declined", "closed",
)
OWNER_AREAS = ("sf_lv", "sf_state", "farm", "personal")
ELIGIBILITY = ("confirmed", "potentially_eligible", "ineligible", "unknown")
WORK_KINDS = ("requirement", "checklist", "document", "budget", "draft")
WORK_STATUSES = ("open", "done", "blocked")
FACT_CONFIDENCE = ("confirmed", "estimate")
PROFILE_KINDS = ("business", "farm", "professional", "project")
SOURCE_KINDS = ("rss", "api", "official", "manual", "careers")
REVIEW_STATUSES = ("pending", "accepted", "rejected")
FINDING_CONFIDENCE = ("low", "medium", "high")

KIND_LABELS = {
    "grant": "Grant",
    "loan": "Loan",
    "business": "Business",
    "land": "Land",
    "ag_grant": "Agricultural grant",
    "business_financing": "Business financing",
    "incentive": "Energy and equipment incentive",
    "contract": "Government contract or RFP",
    "consulting": "Consulting engagement",
    "employment": "Employment",
    "partnership": "Technology partnership",
    "real_estate": "Commercial real estate",
    "equipment": "Used industrial equipment",
    "acquisition": "Business acquisition",
    "tax_incentive": "Tax incentive or rebate",
    "research_funding": "Research and educational funding",
}
STATUS_LABELS = {
    "new": "New",
    "researching": "Researching",
    "applying": "Applying",
    "passed": "Passed",
    "won": "Won",
    "discovered": "Discovered",
    "screening": "Screening",
    "qualified": "Qualified",
    "preparing": "Preparing",
    "submitted": "Submitted",
    "awaiting_decision": "Awaiting decision",
    "awarded": "Awarded",
    "declined": "Declined",
    "closed": "Closed",
}
OWNER_AREA_LABELS = {
    "sf_lv": "SF/LV",
    "sf_state": "SF State",
    "farm": "Farm",
    "personal": "Personal",
}
ELIGIBILITY_LABELS = {
    "confirmed": "Confirmed",
    "potentially_eligible": "Potentially eligible",
    "ineligible": "Ineligible",
    "unknown": "Unknown",
}
WINDOW_DAYS = 30
SOURCE_URL_MAX = 1000
LOAN_KINDS = frozenset({"loan", "business_financing"})
GRANT_KINDS = frozenset({"grant", "ag_grant", "incentive", "tax_incentive", "research_funding"})
IN_PROGRESS = frozenset({"applying", "preparing", "submitted", "awaiting_decision"})
DISCOVERED = frozenset({"new", "discovered"})
AWARDED = frozenset({"won", "awarded"})
DECLINED = frozenset({"passed", "declined"})
CLOSED = frozenset({"closed", "passed", "declined", "won", "awarded"})
SAVED_VIEWS = {
    "ag_funding": {
        "label": "Agricultural funding",
        "kinds": ("grant", "ag_grant", "loan", "incentive"),
        "areas": ("farm",),
        "tokens": ("ag", "farm", "nrcs", "usda", "crop", "soil"),
    },
    "bakery_expansion": {
        "label": "Bakery expansion",
        "kinds": ("grant", "loan", "business_financing", "equipment", "incentive"),
        "areas": ("sf_lv",),
        "tokens": ("bakery", "oven", "kitchen", "food"),
    },
    "tech_consulting": {
        "label": "Technology consulting",
        "kinds": ("consulting", "contract", "partnership"),
        "areas": (),
        "tokens": ("consult", "software", "technology", "rfp"),
    },
    "career": {
        "label": "Career development",
        "kinds": ("employment", "research_funding"),
        "areas": ("personal", "sf_state"),
        "tokens": ("job", "career", "fellowship", "hire"),
    },
    "equipment": {
        "label": "Equipment procurement",
        "kinds": ("equipment", "incentive", "loan"),
        "areas": (),
        "tokens": ("equipment", "tractor", "oven", "machine"),
    },
}


def check_choice(value, allowed, label):
    if value not in allowed:
        raise ValueError(f"invalid {label}")
    return value


def check_source_url(url):
    """http(s) URL, or None. Never opened."""
    if url is None:
        return None
    url = str(url).strip()
    if not url:
        return None
    if len(url) > SOURCE_URL_MAX or " " in url or not url.lower().startswith(("https://", "http://")):
        raise ValueError("source_url must start with http:// or https:// (max 1000 characters)")
    return url


def safe_http_url(url):
    """URL safe to put in an href, or None. Rejects javascript: and bare hosts."""
    try:
        return check_source_url(url)
    except ValueError:
        return None


def check_amounts(amount_min, amount_max):
    """Both ends optional. Each must be a finite number of 0 or more, and min cannot exceed max."""
    cleaned = []
    for name, value in (("amount_min", amount_min), ("amount_max", amount_max)):
        if value is None or value == "":
            cleaned.append(None)
            continue
        try:
            number = parse_amount(value, field=name)
        except ValueError as exc:
            raise ValueError(f"{name} must be a finite number of 0 or more") from exc
        cleaned.append(number)
    if cleaned[0] is not None and cleaned[1] is not None and cleaned[0] > cleaned[1]:
        raise ValueError("amount_min cannot be greater than amount_max")
    return cleaned[0], cleaned[1]


def check_score(value, field, *, maximum=100):
    """Optional 0..maximum score. Blank is None. Uses parse_finite."""
    if value is None or value == "":
        return None
    number = parse_finite(value, allow_negative=False, field=field)
    if number > maximum:
        raise ValueError(f"{field} must be between 0 and {maximum}")
    return number


def check_days(value, field="time_to_benefit_days"):
    if value is None or value == "":
        return None
    return parse_int(value, field=field, min=0, max=36500)


def split_categories(raw):
    """Comma-separated category codes. Unknown codes are refused."""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        parts = [str(p).strip() for p in raw if str(p).strip()]
    else:
        parts = [p.strip() for p in str(raw).split(",") if p.strip()]
    out = []
    for part in parts:
        code = part.lower().replace(" ", "_").replace("-", "_")
        check_choice(code, KINDS, "category")
        if code not in out:
            out.append(code)
    return out


def join_categories(codes):
    return ",".join(codes) if codes else None


def is_repayable(kind, repayable=None):
    if repayable is not None:
        return bool(repayable)
    return kind in LOAN_KINDS


def lifecycle_status(status):
    """Map a stored status onto the lifecycle name used by the dashboard."""
    return {
        "new": "discovered",
        "applying": "preparing",
        "passed": "declined",
        "won": "awarded",
    }.get(status, status)
