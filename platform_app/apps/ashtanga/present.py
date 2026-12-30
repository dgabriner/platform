"""Small display helpers for Ashtanga templates (no queries, no Flask request state)."""
import re

from platform_app.apps.ashtanga.content import fold
from platform_app.apps.ashtanga.models import DRISHTI

BREATH_LABELS = {"inhale": "Inhale", "exhale": "Exhale"}
SIDE_LABELS = {"left": "Left side", "right": "Right side"}
REVIEW_LABELS = {"draft": "Draft", "in_review": "In review", "reviewed": "Reviewed"}


def plural(n, one, many=None):
    return f"{n} {one if n == 1 else (many or one + 's')}"


def step_chips(position):
    """Facts the workbook encoded for one step, as [(kind, text)]. Unencoded facts are left out,
    never shown as zero. The workbook's own START and RETURN markers come first."""
    chips = []
    label = (position.label or "").strip().upper()
    if label.startswith("START"):
        chips.append(("marker", "Start"))
    elif label.startswith("RETURN"):
        chips.append(("marker", "Return"))
    if position.vinyasa_count is not None:
        chips.append(("count", f"Vinyasa {position.vinyasa_count}"))
    if position.breath:
        chips.append(("breath", BREATH_LABELS.get(position.breath, position.breath.title())))
    if position.hold_breaths:
        chips.append(("hold", f"Hold {plural(position.hold_breaths, 'breath')}"))
    if position.side:
        chips.append(("side", SIDE_LABELS.get(position.side, position.side.title())))
    return chips


def review_label(status):
    return REVIEW_LABELS.get(status, (status or "").replace("_", " ").title())


def pose_alt(pose):
    """Alt text for a pose illustration: names it, and says it is a schematic."""
    return f"Schematic illustration of {pose.english_name} ({pose.sanskrit_name})"


def short_series_name(name):
    """Primary Series -> Primary, Advanced A Series -> Advanced A, for chips."""
    return name[:-len(" Series")] if name.endswith(" Series") else name


MATCH_LABELS = {"exact": None, "close": "A close version of this pose", "base-pose": "Shows the base pose, not this exact variation"}
SOURCE_LABELS = {"wikimedia-commons": "Wikimedia Commons"}


def drishti(detail):
    """[(sanskrit, english)] for a pose's gaze points, in order. Empty when unknown."""
    if detail is None:
        return []
    return [DRISHTI[k] for k in detail.drishti_keys if k in DRISHTI]


def match_label(photo):
    return MATCH_LABELS.get(photo.match)


def photo_credit(photo):
    """(creator, licence, source) for the credit line under a photo."""
    source = photo.source or ""
    if source.startswith("openverse:"):
        source = f"{source.partition(':')[2].replace('_', ' ').title()} via Openverse"
    return photo.creator or "Unknown photographer", photo.license, SOURCE_LABELS.get(source, source)


_SLUGGISH = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def preparatory_links(detail, lookup):
    """[(text, pose or None)] for the preparatory list: a slug or a name that matches a pose in the
    library links to it, anything else is plain text. `lookup` is queries.poses_by_slug."""
    if detail is None or not detail.preparatory:
        return []
    keys = []
    for item in detail.preparatory:
        key = item.strip().lower() if _SLUGGISH.fullmatch(item.strip().lower()) else fold(item).replace(" ", "-")
        keys.append(key)
    found = lookup(keys)
    return [(found[k].sanskrit_name if k in found else item, found.get(k)) for item, k in zip(detail.preparatory, keys)]
