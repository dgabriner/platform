"""Watchlists and alerts (P3.0). See docs/alerts.md.

    from platform_app.core.alerts import condition_met, evaluate_alerts, enqueue_evaluation

* rules.py      pure rule logic: describe(), check_rule(), condition_met(), validate_rule()
* evaluator.py  evaluate_alerts(): checks enabled rules against the latest observation,
                records deduped alert_events and in-app notifications, re-arms rules
* managed.py    rules an app keeps in sync with its own rows (Commodities Tracker thresholds)
* tasks.py      the `evaluate_alerts` job (runs after a data refresh)
* cli.py        `flask alerts evaluate`
* views.py      watchlist and alert rule pages
"""
from platform_app.core.alerts.rules import check_rule, condition_met, describe, validate_rule  # noqa: F401
from platform_app.core.alerts.evaluator import enqueue_evaluation, evaluate_alerts  # noqa: F401
