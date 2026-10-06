"""Job-queue task of the alerts layer (registered from core.jobs.init_jobs)."""
from platform_app.core.jobs import job


@job("evaluate_alerts")
def evaluate_alerts_task(series_ids=None, trigger: str = "job"):
    """Evaluate enabled alert rules (all, or only those on `series_ids`)."""
    from platform_app.core.alerts.evaluator import evaluate_alerts
    out = evaluate_alerts(series_ids)
    out["trigger"] = trigger
    return out
