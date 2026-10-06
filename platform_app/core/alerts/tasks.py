"""Job-queue task of the alerts layer (registered from core.jobs.init_jobs)."""
from platform_app.core.extensions import db
from platform_app.core.jobs import job
from platform_app.core.jobs.queue import current_job_id


class AlertRulesFailed(RuntimeError):
    """Some rules could not be recorded this run (see the job's result for the counts)."""


@job("evaluate_alerts")
def evaluate_alerts_task(series_ids=None, trigger: str = "job"):
    """Evaluate enabled alert rules (all, or only those on `series_ids`).

    When some rules failed (an IntegrityError other than the dedupe key), the run still
    finishes every other rule, then the job's `result` gets the full counts (with `failed` and
    `failed_rule_ids`) and the task raises AlertRulesFailed. The job system then treats the job
    as failed: it is queued again with backoff until max_attempts, then marked failed. A retry is
    safe: rules that fired are disarmed and deduped per observation date, so only the failed
    rules can still fire."""
    from platform_app.core.alerts.evaluator import evaluate_alerts
    from platform_app.core.models import Job
    out = evaluate_alerts(series_ids)
    out["trigger"] = trigger
    if not out["failed"]:
        return out
    j = db.session.get(Job, current_job_id()) if current_job_id() else None
    if j is not None:   # kept through run_job's rollback because it is committed here
        j.result = out
        db.session.commit()
    raise AlertRulesFailed(f"{out['failed']} of {out['rules']} alert rules failed "
                           f"(rule ids {out['failed_rule_ids']}); {out['fired']} fired")
