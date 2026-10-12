"""Series price summaries for app pages (latest, period changes, min/max). No network."""
from datetime import date, timedelta

from platform_app.core.extensions import db


def series_price_summary(series_id: int, *, today: date | None = None) -> dict | None:
    """Return latest value, 1w/1m/1y change, and min/max for a series, or None if empty.

    Change fields are (latest - value_on_or_before(today - period)) / value * 100 when a
    prior point exists; otherwise None. Values are floats; dates are ISO strings.
    """
    from platform_app.core.models import Observation

    if series_id is None:
        return None
    today = today or date.today()
    rows = db.session.execute(
        db.select(Observation.date, Observation.value)
        .where(Observation.series_id == series_id)
        .order_by(Observation.date)
    ).all()
    if not rows:
        return None
    dates = [r[0] for r in rows]
    values = [float(r[1]) for r in rows]  # finite-ok: observation column stored finite
    latest_date, latest = dates[-1], values[-1]

    def value_on_or_before(target: date):
        # last observation on or before target
        pick = None
        for d, v in zip(dates, values):
            if d <= target:
                pick = v
            else:
                break
        return pick

    def pct_change(prior):
        if prior is None or prior == 0:
            return None
        return round((latest - prior) / prior * 100.0, 2)

    return {
        "series_id": series_id,
        "latest": latest,
        "latest_date": latest_date.isoformat(),
        "change_1w_pct": pct_change(value_on_or_before(today - timedelta(days=7))),
        "change_1m_pct": pct_change(value_on_or_before(today - timedelta(days=30))),
        "change_1y_pct": pct_change(value_on_or_before(today - timedelta(days=365))),
        "min": min(values),
        "max": max(values),
    }


def latest_value(series_id: int) -> float | None:
    """Most recent observation value for a series, or None."""
    summary = series_price_summary(series_id)
    return None if summary is None else summary["latest"]
