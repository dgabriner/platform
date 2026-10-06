"""Price change summary and alert flags for watched commodities (fake series only in tests).

Since P3.0 the above / below flags come from the core alert rules that mirror each commodity's
alert_above / alert_below (see models/commodity.py and platform_app.core.alerts.managed). The
flag is computed live from the latest observation, as before: at or above the above-threshold
wins, else at or below the below-threshold. A rule turned off on the Alerts page shows no flag.
"""
from platform_app.core.alerts.managed import managed_rules
from platform_app.core.alerts.rules import condition_met
from platform_app.core.data.summary import series_price_summary


def commodity_rules(commodities) -> dict:
    """managed_ref -> core AlertRule for these commodities (one query per workspace)."""
    from platform_app.apps.commodities.models.commodity import MANAGED_BY
    out = {}
    for ws_id in {c.workspace_id for c in commodities}:
        out.update(managed_rules(MANAGED_BY, ws_id))
    return out


def commodity_row_summary(commodity, rules: dict | None = None) -> dict:
    """Build a display row: price summary from linked series plus above/below alert flags."""
    from platform_app.apps.commodities.models.commodity import rule_ref
    rules = commodity_rules([commodity]) if rules is None else rules
    summary = series_price_summary(commodity.series_id) if commodity.series_id else None
    latest = summary["latest"] if summary else None
    alert = threshold = None
    if latest is not None:
        for kind in ("above", "below"):
            rule = rules.get(rule_ref(commodity.id, kind))
            if rule is not None and rule.enabled and condition_met(rule.kind, rule.threshold, latest):
                alert, threshold = kind, rule.threshold
                break
    return {
        "commodity": commodity,
        "summary": summary,
        "alert": alert,
        "alert_threshold": threshold,
    }


def watched_summaries(commodities) -> list[dict]:
    """Summaries for watched commodities that have a linked series (or all with watching=True)."""
    watched = [c for c in commodities if c.watching]
    rules = commodity_rules(watched)
    return [commodity_row_summary(c, rules) for c in watched]
