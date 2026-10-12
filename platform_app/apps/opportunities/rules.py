"""Shared checks for opportunities: type, status, owner area, source URL, amount range.

No network. A source URL is stored and rendered only. It is never fetched.
"""
from platform_app.apps.opportunities.numbers import parse_amount

KINDS = ("grant", "loan", "business", "land")
STATUSES = ("new", "researching", "applying", "passed", "won")
OWNER_AREAS = ("sf_lv", "sf_state", "farm", "personal")
KIND_LABELS = {"grant": "Grant", "loan": "Loan", "business": "Business", "land": "Land"}
STATUS_LABELS = {
    "new": "New",
    "researching": "Researching",
    "applying": "Applying",
    "passed": "Passed",
    "won": "Won",
}
OWNER_AREA_LABELS = {
    "sf_lv": "SF/LV",
    "sf_state": "SF State",
    "farm": "Farm",
    "personal": "Personal",
}
WINDOW_DAYS = 30
SOURCE_URL_MAX = 1000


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
