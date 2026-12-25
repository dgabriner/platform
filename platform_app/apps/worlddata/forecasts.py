"""Forecast calibration helpers. Brier score is for binary outcomes only."""
from platform_app.core.numbers import parse_finite


def parse_probability(raw) -> float | None:
    if raw is None or raw == "":
        return None
    value = parse_finite(raw, field="probability")
    if value < 0 or value > 1:
        raise ValueError("probability must be between 0 and 1")
    return value


def brier_score(probability: float, hit: bool) -> float:
    """(p - outcome)^2 with outcome 1 for hit and 0 for miss."""
    p = parse_finite(probability, field="probability")
    if p < 0 or p > 1:
        raise ValueError("probability must be between 0 and 1")
    outcome = 1.0 if hit else 0.0
    return (p - outcome) ** 2


def mean_brier(rows) -> float | None:
    """rows: iterable of (probability, outcome) where outcome is hit or miss."""
    scores = []
    for probability, outcome in rows:
        if outcome not in ("hit", "miss") or probability is None:
            continue
        scores.append(brier_score(probability, outcome == "hit"))
    if not scores:
        return None
    return sum(scores) / len(scores)
