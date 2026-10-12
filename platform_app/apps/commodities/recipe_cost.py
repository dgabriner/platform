"""SourFlour recipe cost from stored prices. Pure functions; no database.

Period percents use only lines that have both a current price and a prior price.
The full current cost still includes lines that have no prior, and the result
counts how many lines were left out of each percent. Non-finite weights and
prices are left out. This is a recipe cost, not a basket index.
"""
from datetime import timedelta

from platform_app.core.numbers import finite

WEIGHT_MAX = 1_000_000.0
WINDOWS = (("week", 7), ("month", 30), ("year", 365))


def price_on_or_before(points, target):
    """Last finite price on or before `target`. `points` is sorted by date."""
    pick = None
    for day, value in points:
        if day > target:
            break
        number = finite(value)
        if number is not None:
            pick = number
    return pick


def recipe_cost(lines, as_of):
    """Cost for recipe lines. Each line has ingredient_name, weight, and points."""
    included = []
    current = 0.0
    for line in lines:
        weight = finite(getattr(line, "weight", None))
        if weight is None or weight <= 0 or weight > WEIGHT_MAX:
            continue
        points = list(getattr(line, "points", None) or [])
        now = price_on_or_before(points, as_of)
        if now is None:
            continue
        priors = {}
        for name, days in WINDOWS:
            priors[name] = price_on_or_before(points, as_of - timedelta(days=days))
        current += weight * now
        included.append({
            "name": line.ingredient_name,
            "weight": weight,
            "price": now,
            "cost": weight * now,
            "priors": priors,
        })
    periods = {}
    for name, _days in WINDOWS:
        now_cost = 0.0
        prior_cost = 0.0
        used = 0
        excluded = 0
        for row in included:
            prior = row["priors"][name]
            if prior is None or prior == 0:
                excluded += 1
                continue
            now_cost += row["weight"] * row["price"]
            prior_cost += row["weight"] * prior
            used += 1
        pct = None
        if prior_cost:
            pct = round((now_cost - prior_cost) / prior_cost * 100.0, 2)
        periods[name] = {
            "now": round(now_cost, 2),
            "prior": round(prior_cost, 2),
            "pct": pct,
            "used": used,
            "excluded": excluded,
        }
    return {"current": round(current, 2), "lines": included, "periods": periods}


def shocked_cost(total, change_pct):
    """Scale a cost by a finite percent from -100 to 500. None when the move is refused."""
    change = finite(change_pct)
    if change is None or change < -100 or change > 500:
        return None
    total = finite(total)
    if total is None:
        return None
    return round(total * (1.0 + change / 100.0), 2)


def indexed_trends(named_points, cap=80):
    """Weekly last price, rebased so the first finite point is 100, forward filled.

    `named_points` is a list of {"name", "points": [(date, value), ...]}.
    Shared week labels, about `cap` weeks, first and last week kept.
    """
    weekly = []
    labels = []
    seen = set()
    for series in named_points:
        by_week = {}
        for day, value in series.get("points") or []:
            number = finite(value)
            if number is None:
                continue
            label = _week_label(day)
            by_week[label] = number
        if not by_week:
            continue
        weekly.append((series["name"], by_week))
        for label in by_week:
            if label not in seen:
                seen.add(label)
                labels.append(label)
    labels.sort()
    labels = _thin(labels, cap)
    lines = []
    for name, by_week in weekly:
        raw = []
        last = None
        started = False
        base = None
        for label in labels:
            if label in by_week:
                last = by_week[label]
                started = True
            if not started or last is None:
                raw.append(None)
                continue
            if base is None:
                base = last
            raw.append(None if base == 0 else round(last / base * 100.0, 2))
        lines.append({
            "name": name,
            "points": [
                {"date": label, "value": value}
                for label, value in zip(labels, raw) if value is not None
            ],
        })
    return lines


def _week_label(day):
    year, week, _weekday = day.isocalendar()
    return f"{year}-W{week:02d}"


def _thin(labels, cap):
    if len(labels) <= cap:
        return labels
    if cap < 2:
        return labels[:1]
    step = (len(labels) - 1) / (cap - 1)
    picked = []
    seen = set()
    for i in range(cap):
        label = labels[min(len(labels) - 1, round(i * step))]
        if label not in seen:
            seen.add(label)
            picked.append(label)
    return picked
