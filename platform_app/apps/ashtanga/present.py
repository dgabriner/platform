"""Small display helpers for Ashtanga templates (no queries, no Flask request state)."""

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
