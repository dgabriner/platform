"""Commodity detail (P4.0): everything about one commodity of the current workspace, read from
the series store. Used by the /commodities/<id> page and /api/v1/commodities/<id>/detail.

    commodity_detail(commodity) -> {
        "commodity", "series" (core Series or None), "summary" (latest, 1w/1m/1y, min/max),
        "range_5y" (low, high, average, points, since, position_pct), "seasonality" (month-of-
        year average vs current year monthly averages), "recent" (newest first, with the change
        from the previous point), "rules" (alert rules on its series in this workspace, its own
        thresholds first), "watchlists" (this workspace's watchlists that follow its series),
        "alert" / "alert_threshold" (live flag, as on the home page)}

No network: values come from observations already stored (seeded fake series in the demo).
"""
from datetime import date, timedelta

from platform_app.core.extensions import db

RECENT_LIMIT = 20
RANGE_YEARS = 5
MONTH_LABELS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def seasonality(series_id: int, *, today: date | None = None) -> dict | None:
    """Month-of-year average across all stored observations, plus this calendar year's monthly
    averages. Used as the seasonality overlay on the detail chart. None with no observations.

    Aggregates run in SQL (group by month); nothing loads every daily point into Python."""
    from platform_app.core.models import Observation
    today = today or date.today()
    month = db.func.extract("month", Observation.date)
    hist = db.session.execute(
        db.select(month, db.func.avg(Observation.value), db.func.count())
        .where(Observation.series_id == series_id).group_by(month)).all()
    if not hist:
        return None
    avg_by = {int(m): float(a) for m, a, _n in hist}
    year_start = date(today.year, 1, 1)
    cur = db.session.execute(
        db.select(month, db.func.avg(Observation.value))
        .where(Observation.series_id == series_id,
               Observation.date >= year_start, Observation.date <= today)
        .group_by(month)).all()
    cur_by = {int(m): float(a) for m, a in cur}
    months = []
    for i, label in enumerate(MONTH_LABELS, start=1):
        months.append({
            "month": i, "label": label,
            "avg": round(avg_by[i], 4) if i in avg_by else None,
            "current": round(cur_by[i], 4) if i in cur_by else None,
        })
    return {"year": today.year, "months": months}




def five_year_range(series_id: int, *, today: date | None = None) -> dict | None:
    """Low, high and average of the last RANGE_YEARS years, and where the latest value sits in
    that range (0 = at the low, 100 = at the high). None without observations in the window.

    Aggregates run in SQL (one query); only the latest value in the window is loaded for
    position_pct (second query, one row)."""
    from platform_app.core.models import Observation
    today = today or date.today()
    since = today - timedelta(days=365 * RANGE_YEARS + RANGE_YEARS // 4)
    window = (Observation.series_id == series_id, Observation.date >= since)
    low, high, average, points, earliest = db.session.execute(
        db.select(db.func.min(Observation.value), db.func.max(Observation.value),
                  db.func.avg(Observation.value), db.func.count(),
                  db.func.min(Observation.date)).where(*window)).one()
    if not points:
        return None
    latest = db.session.execute(
        db.select(Observation.value).where(*window)
        .order_by(Observation.date.desc()).limit(1)).scalar_one()
    low, high, latest = float(low), float(high), float(latest)
    position = round((latest - low) / (high - low) * 100.0, 1) if high > low else None
    return {"low": low, "high": high, "average": round(float(average), 4),
            "points": int(points), "since": earliest.isoformat(), "position_pct": position}


def recent_observations(series_id: int, limit: int = RECENT_LIMIT) -> list[dict]:
    """Newest `limit` observations, each with the change from the point before it."""
    from platform_app.core.models import Observation
    rows = db.session.execute(
        db.select(Observation.date, Observation.value).where(Observation.series_id == series_id)
        .order_by(Observation.date.desc()).limit(limit + 1)).all()
    out = []
    for i, (d, v) in enumerate(rows[:limit]):
        prev = float(rows[i + 1][1]) if i + 1 < len(rows) else None
        v = float(v)
        change = round(v - prev, 6) if prev is not None else None
        pct = round((v - prev) / prev * 100.0, 2) if prev not in (None, 0) else None
        out.append({"date": d.isoformat(), "value": v, "change": change, "change_pct": pct})
    return out


def series_rules(commodity) -> list:
    """Alert rules on the commodity's series in its workspace; its own thresholds first."""
    from platform_app.apps.commodities.models.commodity import MANAGED_BY, RULE_KINDS, rule_ref
    from platform_app.core.models import AlertRule
    if not commodity.series_id:
        return []
    rows = db.session.execute(AlertRule.scoped().where(AlertRule.series_id == commodity.series_id)
                              .order_by(AlertRule.id)).scalars().all()
    own = {rule_ref(commodity.id, k) for k in RULE_KINDS}
    return sorted(rows, key=lambda r: (not (r.managed_by == MANAGED_BY and r.managed_ref in own), r.id))


def following_watchlists(commodity) -> list:
    """This workspace's watchlists that include the commodity's series."""
    from platform_app.core.models import Watchlist, WatchlistItem
    if not commodity.series_id:
        return []
    stmt = (Watchlist.scoped().join(WatchlistItem, WatchlistItem.watchlist_id == Watchlist.id)
            .where(WatchlistItem.series_id == commodity.series_id,
                   WatchlistItem.workspace_id == Watchlist.workspace_id)
            .order_by(Watchlist.name))
    return db.session.execute(stmt).scalars().unique().all()


def commodity_detail(commodity, *, today: date | None = None) -> dict:
    from platform_app.apps.commodities.pricing import commodity_row_summary
    from platform_app.apps.commodities.sources import placeholder_note
    from platform_app.core.models import Series
    row = commodity_row_summary(commodity)
    sid = commodity.series_id
    return {
        "commodity": commodity,
        "series": db.session.get(Series, sid) if sid else None,
        "summary": row["summary"],
        "alert": row["alert"],
        "alert_threshold": row["alert_threshold"],
        "range_5y": five_year_range(sid, today=today) if sid else None,
        "seasonality": seasonality(sid, today=today) if sid else None,
        "recent": recent_observations(sid) if sid else [],
        "rules": series_rules(commodity),
        "watchlists": following_watchlists(commodity),
        "placeholder_source": placeholder_note(commodity.name),
        "lineage": _lineage(commodity, sid),
        "intel": _intel(commodity),
    }


def _lineage(commodity, sid):
    from platform_app.apps.commodities.lineage import lineage_for
    from platform_app.core.models import Series
    series = db.session.get(Series, sid) if sid else None
    latest = None
    if sid:
        from platform_app.core.models import Observation
        latest = db.session.execute(
            db.select(Observation.date).where(Observation.series_id == sid)
            .order_by(Observation.date.desc()).limit(1)).scalar()
    return lineage_for(commodity, series, latest_date=latest)


def _intel(commodity):
    from platform_app.apps.commodities.intel import intelligence_row
    from platform_app.core.models import Series
    series = db.session.get(Series, commodity.series_id) if commodity.series_id else None
    return intelligence_row(commodity, series=series)
