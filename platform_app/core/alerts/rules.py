"""Pure alert rule logic (no database writes).

Kinds (threshold is a plain number; for the percent kinds it is a positive percent):

    above      latest value >= threshold
    below      latest value <= threshold
    pct_up     (latest - base) / |base| * 100 >= threshold
    pct_down   (latest - base) / |base| * 100 <= -threshold

`base` is the last observation on or before (latest date - window_days). Without a base, or
with a base of 0, a percent rule has no answer (None) and the evaluator leaves it alone.
"""
from datetime import date, timedelta

from platform_app.core.extensions import db
from platform_app.core.models.alert import ALERT_KINDS, KIND_LABELS, PCT_KINDS
from platform_app.core.numbers import parse_finite

MAX_WINDOW_DAYS = 3660


def _num(x: float) -> str:
    return f"{x:g}"


def describe(kind: str, threshold: float, window_days: int | None = None) -> str:
    label = KIND_LABELS.get(kind, kind)
    if kind in PCT_KINDS:
        return f"{label} {_num(threshold)}% over {window_days} days"
    return f"{label} {_num(threshold)}"


def validate_rule(kind: str, threshold, window_days) -> tuple[str, float, int | None]:
    """Normalize rule fields or raise ValueError with a message fit for a form or a 422."""
    if kind not in ALERT_KINDS:
        raise ValueError(f"kind must be one of {', '.join(ALERT_KINDS)}")
    if threshold is None:
        raise ValueError("threshold is required")
    threshold = parse_finite(threshold, field="threshold")
    if kind in PCT_KINDS:
        if window_days is None:
            raise ValueError("window_days is required for percent change rules")
        window_days = int(window_days)
        if not 1 <= window_days <= MAX_WINDOW_DAYS:
            raise ValueError(f"window_days must be between 1 and {MAX_WINDOW_DAYS}")
        if threshold <= 0:
            raise ValueError("threshold for a percent change rule is a positive percent, e.g. 5")
    else:
        window_days = None
    return kind, threshold, window_days


def pct_change(value: float, base: float | None) -> float | None:
    if base is None or base == 0:
        return None
    return (value - base) / abs(base) * 100.0


def condition_met(kind: str, threshold: float, value: float, base: float | None = None) -> bool | None:
    """True or False, or None when a percent rule has no usable base value."""
    if kind == "above":
        return value >= threshold
    if kind == "below":
        return value <= threshold
    change = pct_change(value, base)
    if change is None:
        return None
    if kind == "pct_up":
        return change >= threshold
    if kind == "pct_down":
        return change <= -threshold
    raise ValueError(f"unknown kind {kind!r}")


def latest_point(series_id: int) -> tuple[date, float] | None:
    from platform_app.core.models import Observation
    row = db.session.execute(
        db.select(Observation.date, Observation.value).where(Observation.series_id == series_id)
        .order_by(Observation.date.desc()).limit(1)).first()
    return (row[0], float(row[1])) if row else None  # finite-ok: observation column stored finite


def point_on_or_before(series_id: int, day: date) -> tuple[date, float] | None:
    from platform_app.core.models import Observation
    row = db.session.execute(
        db.select(Observation.date, Observation.value)
        .where(Observation.series_id == series_id, Observation.date <= day)
        .order_by(Observation.date.desc()).limit(1)).first()
    return (row[0], float(row[1])) if row else None  # finite-ok: observation column stored finite


def check_rule(rule, latest: tuple[date, float] | None = None) -> dict | None:
    """Evaluate one rule against its series' latest observation (or `latest`). Returns
    {"met", "date", "value", "base_date", "base_value", "change_pct"} or None when the series
    has no observations. "met" is None when a percent rule has no base."""
    latest = latest if latest is not None else latest_point(rule.series_id)
    if latest is None:
        return None
    day, value = latest
    base_date = base_value = None
    if rule.kind in PCT_KINDS:
        base = point_on_or_before(rule.series_id, day - timedelta(days=rule.window_days or 0))
        if base is not None:
            base_date, base_value = base
    change = pct_change(value, base_value) if rule.kind in PCT_KINDS else None
    return {"met": condition_met(rule.kind, rule.threshold, value, base_value), "date": day, "value": value,
            "base_date": base_date, "base_value": base_value,
            "change_pct": round(change, 4) if change is not None else None}
