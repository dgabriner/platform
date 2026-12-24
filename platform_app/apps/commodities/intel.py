"""Morning intelligence from stored observations. No network.

Period changes use the latest observation date as the as-of date, so a monthly
series does not report a 0 percent weekly change just because today is mid-month.
"""
from __future__ import annotations

import math
from datetime import date, timedelta

from platform_app.apps.commodities.lineage import lineage_for
from platform_app.core.extensions import db
from platform_app.core.numbers import finite

PERIODS = (("1d", 1), ("1w", 7), ("1m", 30), ("1q", 91), ("1y", 365))


def series_points(series_id: int) -> list[tuple[date, float]]:
    from platform_app.core.models import Observation
    if not series_id:
        return []
    rows = db.session.execute(
        db.select(Observation.date, Observation.value)
        .where(Observation.series_id == series_id)
        .order_by(Observation.date)
    ).all()
    out = []
    for day, value in rows:
        number = finite(value)
        if number is not None:
            out.append((day, number))
    return out


def value_on_or_before(points, target: date):
    pick = None
    for day, value in points:
        if day > target:
            break
        pick = (day, value)
    return pick


def pct_change(old, new):
    old, new = finite(old), finite(new)
    if old is None or new is None or old == 0:
        return None
    return round((new - old) / old * 100.0, 2)


def percentile_rank(values, latest) -> float | None:
    latest = finite(latest)
    clean = [finite(v) for v in values]
    clean = [v for v in clean if v is not None]
    if latest is None or not clean:
        return None
    below = sum(1 for v in clean if v < latest)
    equal = sum(1 for v in clean if v == latest)
    return round(100.0 * (below + 0.5 * equal) / len(clean), 1)


def volatility_pct(points, window: int = 30) -> float | None:
    """Sample standard deviation of period returns, in percent. Needs 3 returns."""
    if len(points) < 4:
        return None
    sample = points[-(window + 1):]
    rets = []
    for i in range(1, len(sample)):
        prev, cur = sample[i - 1][1], sample[i][1]
        if prev:
            rets.append((cur - prev) / prev)
    if len(rets) < 3:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return round(math.sqrt(var) * 100.0, 2)


def intelligence_row(commodity, *, today: date | None = None, series=None) -> dict:
    today = today or date.today()
    points = series_points(commodity.series_id) if commodity.series_id else []
    latest_date = points[-1][0] if points else None
    latest = points[-1][1] if points else None
    changes = {}
    if latest_date is not None:
        for name, days in PERIODS:
            prior = value_on_or_before(points, latest_date - timedelta(days=days))
            # A prior on the same date is not a lookback.
            if prior is None or prior[0] == latest_date:
                changes[name] = None
            else:
                changes[name] = pct_change(prior[1], latest)
    values = [v for _d, v in points]
    pctile = percentile_rank(values, latest) if latest is not None else None
    vol = volatility_pct(points)
    unusual = False
    reasons = []
    week = changes.get("1w")
    if week is not None and vol is not None and abs(week) >= max(2.0 * vol, 5.0):
        unusual = True
        reasons.append(f"1w move {week:+.2f}% is large versus {vol:.2f}% volatility")
    if pctile is not None and (pctile >= 95 or pctile <= 5):
        unusual = True
        reasons.append(f"latest sits at the {pctile:g} percentile of stored history")
    line = lineage_for(commodity, series, today=today, latest_date=latest_date)
    return {
        "commodity": commodity,
        "latest": latest,
        "latest_date": latest_date.isoformat() if latest_date else None,
        "changes": changes,
        "percentile": pctile,
        "volatility_pct": vol,
        "unusual": unusual,
        "unusual_reasons": reasons,
        "points": len(points),
        "lineage": line,
        "min": min(values) if values else None,
        "max": max(values) if values else None,
    }


def dashboard_payload(commodities, *, today: date | None = None, list_id: int | None = None) -> dict:
    from platform_app.apps.commodities.models.watch_list import WatchList, WatchListItem
    from platform_app.core.models import Series

    today = today or date.today()
    lists = db.session.execute(WatchList.scoped().order_by(WatchList.name)).scalars().all()
    selected = None
    rows = list(commodities)
    if list_id:
        selected = db.session.execute(WatchList.scoped().where(WatchList.id == list_id)).scalar()
        if selected is not None:
            ids = {item.commodity_id for item in db.session.execute(
                WatchListItem.scoped().where(WatchListItem.watch_list_id == selected.id)).scalars()}
            rows = [c for c in rows if c.id in ids]
    watched = [c for c in rows if c.watching] or rows
    intel = []
    for commodity in watched:
        series = db.session.get(Series, commodity.series_id) if commodity.series_id else None
        intel.append(intelligence_row(commodity, today=today, series=series))
    movers = sorted(
        [r for r in intel if r["changes"].get("1w") is not None],
        key=lambda r: abs(r["changes"]["1w"]),
        reverse=True,
    )
    unusual = [r for r in intel if r["unusual"]]
    stale = [r for r in intel if r["lineage"]["stale"] or r["latest"] is None]
    proxies = [r for r in intel if r["lineage"]["placeholder"]]
    as_of_dates = [r["latest_date"] for r in intel if r["latest_date"]]
    return {
        "as_of": today.isoformat(),
        "latest_observation": max(as_of_dates) if as_of_dates else None,
        "lists": lists,
        "selected_list": selected,
        "rows": intel,
        "movers": movers[:8],
        "unusual": unusual,
        "stale": stale,
        "proxies": proxies,
        "watching": sum(1 for c in commodities if c.watching),
    }


def rebased_chart(commodities, *, cap: int = 80) -> list[dict]:
    from platform_app.apps.commodities.recipe_cost import indexed_trends
    named = []
    for commodity in commodities:
        if not commodity.series_id:
            continue
        points = series_points(commodity.series_id)
        if points:
            named.append({"name": commodity.name, "points": points})
    return indexed_trends(named, cap=cap)
