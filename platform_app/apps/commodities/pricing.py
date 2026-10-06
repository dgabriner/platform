"""Price change summary and alert flags for watched commodities (fake series only in tests)."""
from platform_app.core.data.summary import series_price_summary


def commodity_row_summary(commodity) -> dict:
    """Build a display row: price summary from linked series plus above/below alert flags."""
    summary = series_price_summary(commodity.series_id) if commodity.series_id else None
    latest = summary["latest"] if summary else None
    alert = None
    if latest is not None:
        if commodity.alert_above is not None and latest >= commodity.alert_above:
            alert = "above"
        elif commodity.alert_below is not None and latest <= commodity.alert_below:
            alert = "below"
    return {
        "commodity": commodity,
        "summary": summary,
        "alert": alert,
    }


def watched_summaries(commodities) -> list[dict]:
    """Summaries for watched commodities that have a linked series (or all with watching=True)."""
    rows = []
    for c in commodities:
        if not c.watching:
            continue
        rows.append(commodity_row_summary(c))
    return rows
