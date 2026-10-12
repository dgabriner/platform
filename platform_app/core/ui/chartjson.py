"""JSON for a chart data attribute. Safe to drop into a single-quoted HTML attribute."""
import json


def chart_json(payload) -> str:
    """Compact JSON with quotes, apostrophes, and < escaped so the attribute stays intact."""
    raw = json.dumps(payload, separators=(",", ":"))
    return raw.replace("&", "\\u0026").replace("'", "\\u0027").replace("<", "\\u003c")
