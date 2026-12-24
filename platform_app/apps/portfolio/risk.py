"""Portfolio risk metrics from a NAV or price path. Pure functions; no database.

Formulas (also on the Research page):
- simple return_t = NAV_t / NAV_{t-1} - 1
- max drawdown = min(NAV_t / peak_t - 1)
- sample volatility uses n-1; annualized = daily * sqrt(252)
- Sharpe = (mean daily excess / sample stdev) * sqrt(252); default rf = 0
- Sortino uses downside deviation of min(0, r - mar) with n-1; default mar = 0
- correlation is Pearson on aligned daily returns
- HHI = sum of squared weights
Missing or non-finite points are dropped. A path shorter than 2 prices returns None metrics.
"""
import math

from platform_app.core.numbers import finite

TRADING_DAYS = 252


def clean_path(values):
    out = []
    for value in values:
        parsed = finite(value)
        if parsed is None:
            continue
        out.append(parsed)
    return out


def simple_returns(values):
    path = clean_path(values)
    rets = []
    for i in range(1, len(path)):
        prev = path[i - 1]
        if prev == 0:
            continue
        rets.append(path[i] / prev - 1.0)
    return rets


def max_drawdown(values):
    path = clean_path(values)
    if len(path) < 2:
        return None
    peak = path[0]
    worst = 0.0
    for value in path:
        if value > peak:
            peak = value
        if peak > 0:
            worst = min(worst, value / peak - 1.0)
    return worst


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def sample_stdev(xs):
    if len(xs) < 2:
        return None
    mean = _mean(xs)
    var = sum((x - mean) ** 2 for x in xs) / (len(xs) - 1)
    return math.sqrt(var)


def annualized_volatility(values):
    stdev = sample_stdev(simple_returns(values))
    return None if stdev is None else stdev * math.sqrt(TRADING_DAYS)


def sharpe_ratio(values, *, rf_annual=0.0):
    rets = simple_returns(values)
    stdev = sample_stdev(rets)
    if stdev is None or stdev == 0:
        return None
    rf_daily = (finite(rf_annual) or 0.0) / TRADING_DAYS
    excess = [r - rf_daily for r in rets]
    return (_mean(excess) / stdev) * math.sqrt(TRADING_DAYS)


def sortino_ratio(values, *, mar_annual=0.0):
    rets = simple_returns(values)
    if len(rets) < 2:
        return None
    mar = (finite(mar_annual) or 0.0) / TRADING_DAYS
    downside = [min(0.0, r - mar) for r in rets]
    dstd = math.sqrt(sum(d * d for d in downside) / (len(rets) - 1))
    if dstd == 0:
        return None
    return ((_mean(rets) - mar) / dstd) * math.sqrt(TRADING_DAYS)


def correlation(xs, ys):
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    mx, my = _mean(xs), _mean(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx == 0 or dy == 0:
        return None
    return num / (dx * dy)


def rolling_correlation(xs, ys, window):
    if window < 2 or len(xs) != len(ys):
        return []
    out = []
    for i in range(window, len(xs) + 1):
        out.append(correlation(xs[i - window:i], ys[i - window:i]))
    return out


def hhi(weights):
    parsed = [finite(w) for w in weights]
    parsed = [w for w in parsed if w is not None and w > 0]
    total = sum(parsed)
    if total <= 0:
        return None
    shares = [w / total for w in parsed]
    return sum(s * s for s in shares)


def concentration(rows, key):
    """Weight, HHI, and top share for a grouping key on allocation-like rows."""
    buckets = {}
    for row in rows:
        value = finite(row.get("value"))
        if value is None or value <= 0:
            continue
        label = row.get(key) or "unclassified"
        buckets[label] = buckets.get(label, 0.0) + value
    total = sum(buckets.values())
    items = []
    for name, value in sorted(buckets.items(), key=lambda item: (-item[1], item[0])):
        items.append({
            "name": name,
            "value": round(value, 2),
            "weight": round(value / total * 100.0, 2) if total else None,
        })
    weights = [item["value"] for item in items]
    top = items[0]["weight"] if items else None
    return {"rows": items, "hhi": hhi(weights), "top_weight": top, "total": round(total, 2)}


def metrics_from_nav(values, *, rf_annual=0.0):
    path = clean_path(values)
    return {
        "points": len(path),
        "start": path[0] if path else None,
        "end": path[-1] if path else None,
        "total_return": None if len(path) < 2 or path[0] == 0 else path[-1] / path[0] - 1.0,
        "max_drawdown": max_drawdown(path),
        "volatility": annualized_volatility(path),
        "sharpe": sharpe_ratio(path, rf_annual=rf_annual),
        "sortino": sortino_ratio(path, mar_annual=rf_annual),
        "formula": {
            "max_drawdown": "min(NAV_t / running peak - 1)",
            "volatility": "sample stdev of daily returns * sqrt(252)",
            "sharpe": "(mean daily excess / sample stdev) * sqrt(252)",
            "sortino": "(mean daily return - MAR) / downside deviation * sqrt(252)",
        },
    }
