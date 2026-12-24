"""Time-series transforms for the research workbench. No look-ahead past as_of."""
from __future__ import annotations

from datetime import date, timedelta

from platform_app.core.numbers import finite_or_skip

TRANSFORMS = (
    "level", "rebase", "pct_change", "yoy", "mom", "moving_average",
)


def as_points(rows, as_of: date | None = None) -> list[tuple[date, float]]:
    """Normalize observation rows to sorted (date, value), dropping non-finite values.

    rows: iterable of (date, value) or objects with .date and .value.
    """
    out = []
    for row in rows:
        if isinstance(row, (tuple, list)):
            day, value = row[0], row[1]
        else:
            day, value = row.date, row.value
        if isinstance(day, str):
            day = date.fromisoformat(day[:10])
        number = finite_or_skip(value)
        if number is None:
            continue
        if as_of is not None and day > as_of:
            continue
        out.append((day, number))
    out.sort(key=lambda p: p[0])
    return out


def rebase(points, base: float = 100.0) -> list[tuple[date, float]]:
    if not points:
        return []
    first = points[0][1]
    if first == 0:
        return []
    return [(d, base * v / first) for d, v in points]


def pct_change(points) -> list[tuple[date, float]]:
    out = []
    prev = None
    for day, value in points:
        if prev is not None and prev != 0:
            out.append((day, (value - prev) / prev * 100.0))
        prev = value
    return out


def mom(points) -> list[tuple[date, float]]:
    """Month-over-month using the last observation in each calendar month."""
    by_month = {}
    for day, value in points:
        by_month[(day.year, day.month)] = (day, value)
    months = [by_month[k] for k in sorted(by_month)]
    return pct_change(months)


def yoy(points, lag_days: int = 365) -> list[tuple[date, float]]:
    """Year-over-year percent change versus the latest point at least lag_days earlier."""
    out = []
    for i, (day, value) in enumerate(points):
        target = day - timedelta(days=lag_days)
        prior = None
        for j in range(i - 1, -1, -1):
            if points[j][0] <= target:
                prior = points[j][1]
                break
        if prior is None or prior == 0:
            continue
        out.append((day, (value - prior) / prior * 100.0))
    return out


def moving_average(points, window: int = 20) -> list[tuple[date, float]]:
    if window < 1:
        raise ValueError("window must be >= 1")
    out = []
    for i in range(window - 1, len(points)):
        chunk = [points[k][1] for k in range(i - window + 1, i + 1)]
        out.append((points[i][0], sum(chunk) / window))
    return out


def apply_transform(points, name: str, *, window: int = 20) -> list[tuple[date, float]]:
    if name == "level":
        return list(points)
    if name == "rebase":
        return rebase(points)
    if name == "pct_change":
        return pct_change(points)
    if name == "yoy":
        return yoy(points)
    if name == "mom":
        return mom(points)
    if name == "moving_average":
        return moving_average(points, window=window)
    raise ValueError(f"unknown transform {name!r}")


def align(series_points: list[list[tuple[date, float]]]) -> list[tuple[date, list[float]]]:
    """Inner-join several series on date. Dates missing from any series are dropped."""
    if not series_points:
        return []
    maps = [{d: v for d, v in pts} for pts in series_points]
    common = set(maps[0])
    for m in maps[1:]:
        common &= set(m)
    return [(d, [m[d] for m in maps]) for d in sorted(common)]


def rolling_corr(left, right, window: int = 20) -> list[tuple[date, float]]:
    """Pearson correlation of aligned levels over a trailing window. Not causation."""
    if window < 2:
        raise ValueError("window must be >= 2")
    aligned = align([left, right])
    out = []
    for i in range(window - 1, len(aligned)):
        xs = [aligned[k][1][0] for k in range(i - window + 1, i + 1)]
        ys = [aligned[k][1][1] for k in range(i - window + 1, i + 1)]
        corr = _pearson(xs, ys)
        if corr is not None:
            out.append((aligned[i][0], corr))
    return out


def lag_corr(left, right, lag: int = 1) -> float | None:
    """Correlate left[t] with right[t+lag] on aligned dates. lag 0 is contemporaneous."""
    aligned = align([left, right])
    if lag < 0:
        raise ValueError("lag must be >= 0")
    if len(aligned) <= lag + 1:
        return None
    xs = [aligned[i][1][0] for i in range(len(aligned) - lag)]
    ys = [aligned[i + lag][1][1] for i in range(len(aligned) - lag)]
    return _pearson(xs, ys)


def _pearson(xs, ys) -> float | None:
    n = len(xs)
    if n < 2 or n != len(ys):
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = sum((x - mx) ** 2 for x in xs) ** 0.5
    dy = sum((y - my) ** 2 for y in ys) ** 0.5
    if dx == 0 or dy == 0:
        return None
    return num / (dx * dy)


def chart_lines(named_points) -> list[dict]:
    """[{name, points: [(date, value)]}] -> line_chart payload."""
    lines = []
    for name, points in named_points:
        lines.append({
            "name": name,
            "points": [{"date": d.isoformat(), "value": v} for d, v in points],
        })
    return lines
