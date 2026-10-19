"""Alert evaluator: check enabled rules against each series' latest observation.

For every enabled rule (optionally only rules on `series_ids`):

* condition met and the rule is armed: record an `alert_events` row for the latest
  observation date, give every member of the rule's workspace an in-app notification, and
  disarm the rule;
* condition met and the rule is disarmed: nothing (it already fired for this episode);
* condition not met: re-arm the rule, so the next time the condition holds it fires again;
* no observations, or a percent rule without a base value: nothing changes.

`alert_events` is unique per (rule_id, observation_date), so even a re-armed rule never fires
twice for the same observation date, and two evaluators racing on Postgres cannot both record
it (the loser's insert fails on that key and is rolled back; only that unique violation is
treated as "already recorded"; any other IntegrityError rolls that rule back, leaves it armed
with no event, is logged at error level and counted as failed, and the run continues).
Each rule is committed on its own.
Nothing here sends email, SMS or any outside message.
"""
import logging

from sqlalchemy.exc import IntegrityError

from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.alerts")


def _message(rule, series, res) -> tuple[str, str]:
    from platform_app.core.alerts.rules import describe
    cond = describe(rule.kind, rule.threshold, rule.window_days)
    label = rule.name or series.key
    title = f"Alert: {label} is {cond}"[:200]
    body = f"{series.key} ({series.title}) was {res['value']:g} on {res['date'].isoformat()}"
    if res.get("change_pct") is not None:
        body += f", {res['change_pct']:+.2f}% since {res['base_date'].isoformat()} ({res['base_value']:g})"
    body += f". Rule: {cond}."
    return title, body


def _member_user_ids(workspace_id: int) -> list[int]:
    from platform_app.core.models import Membership, User
    return list(db.session.execute(
        db.select(Membership.user_id).join(User, User.id == Membership.user_id)
        .where(Membership.workspace_id == workspace_id, User.active.is_(True))
        .order_by(Membership.user_id)).scalars())


DEDUPE_CONSTRAINT = "uq_alert_events_rule_id"   # UNIQUE (rule_id, observation_date) on alert_events
_SQLITE_DEDUPE_MESSAGE = "UNIQUE constraint failed: alert_events.rule_id, alert_events.observation_date"


def is_dedupe_violation(exc: IntegrityError) -> bool:
    """True only for the alert_events (rule_id, observation_date) unique key. Postgres names the
    constraint (SQLSTATE 23505 plus constraint_name); SQLite only says which columns failed."""
    orig = getattr(exc, "orig", None)
    diag = getattr(orig, "diag", None)
    if diag is not None:   # psycopg
        return getattr(orig, "sqlstate", None) == "23505" and diag.constraint_name == DEDUPE_CONSTRAINT
    return _SQLITE_DEDUPE_MESSAGE in str(orig)


def _fire(rule, series, res, now) -> bool:
    """Record the event and notifications for one rule. True when recorded, False when the
    (rule, observation date) event already exists. Commits. Any IntegrityError other than that
    unique key is rolled back (the rule stays armed, no event) and raised."""
    from platform_app.core.models import AlertEvent, Notification
    rule.armed = False
    rule.last_evaluated_at = now
    exists = db.session.execute(db.select(AlertEvent.id).filter_by(
        rule_id=rule.id, observation_date=res["date"])).first()
    if exists:
        db.session.commit()
        return False
    title, body = _message(rule, series, res)
    ev = AlertEvent(workspace_id=rule.workspace_id, rule_id=rule.id, series_id=rule.series_id,
                    observation_date=res["date"], value=res["value"], base_date=res["base_date"],
                    base_value=res["base_value"], change_pct=res["change_pct"], message=body[:500],
                    created_at=now)
    db.session.add(ev)
    rule.last_fired_at = now
    try:
        db.session.flush()
        from platform_app.core.alerts.subjects import series_source_url
        url = series_source_url(rule.workspace_id, rule.series_id)
        for uid in _member_user_ids(rule.workspace_id):
            db.session.add(Notification(workspace_id=rule.workspace_id, user_id=uid, kind="alert",
                                        title=title, body=body, url=url, alert_event_id=ev.id,
                                        created_at=now))
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()   # nothing of this firing is kept: the rule is armed again in the DB
        if not is_dedupe_violation(exc):
            raise               # any other failure (a foreign key, a NOT NULL) is a real error
        # another evaluator recorded the same (rule, date) first: its event stands, stay disarmed
        rule = db.session.get(type(rule), rule.id)
        if rule is not None:
            rule.armed, rule.last_evaluated_at = False, now
            db.session.commit()
        return False
    log.info("alert fired", extra={"rule_id": rule.id, "workspace_id": rule.workspace_id,
                                   "series_id": rule.series_id, "observation_date": res["date"].isoformat()})
    return True


def evaluate_alerts(series_ids=None, *, rule_ids=None, now=None, include_subjects=None) -> dict:
    """Evaluate enabled rules (all, or those on `series_ids`). Returns counts.

    A rule whose firing hits an IntegrityError other than the dedupe key is logged at error
    level with its id, rolled back (still armed, no event, no notification) and counted in
    `failed` / `failed_rule_ids`; the run goes on with the next rule. Callers decide what a
    failure means (the evaluate_alerts job fails so it retries; the CLI exits 1)."""
    from platform_app.core.alerts.rules import check_rule, latest_point
    from platform_app.core.models import AlertRule, Series
    now = now or utcnow()
    if include_subjects is None:
        include_subjects = not rule_ids
    stmt = db.select(AlertRule.id).where(AlertRule.enabled.is_(True)).order_by(AlertRule.id)
    if series_ids:
        stmt = stmt.where(AlertRule.series_id.in_([int(s) for s in series_ids]))
    if rule_ids:
        stmt = stmt.where(AlertRule.id.in_([int(i) for i in rule_ids]))
    rule_ids = list(db.session.execute(stmt).scalars())
    out = {"rules": len(rule_ids), "fired": 0, "duplicates": 0, "rearmed": 0, "held": 0, "no_data": 0,
           "failed": 0, "failed_rule_ids": []}
    latest_cache = {}
    for rule_id in rule_ids:
        rule = db.session.get(AlertRule, rule_id)
        if rule is None or not rule.enabled:
            continue
        if rule.series_id not in latest_cache:
            latest_cache[rule.series_id] = latest_point(rule.series_id)
        res = check_rule(rule, latest_cache[rule.series_id]) if latest_cache[rule.series_id] else None
        if res is None or res["met"] is None:
            out["no_data"] += 1
            rule.last_evaluated_at = now
        elif not res["met"]:
            if not rule.armed:
                rule.armed = True
                out["rearmed"] += 1
            rule.last_evaluated_at = now
        elif not rule.armed:
            out["held"] += 1
            rule.last_evaluated_at = now
        else:
            series = db.session.get(Series, rule.series_id)
            try:
                out["fired" if _fire(rule, series, res, now) else "duplicates"] += 1
            except IntegrityError as exc:   # not the dedupe key: _fire rolled back, the rule stays armed
                db.session.rollback()
                out["failed"] += 1
                out["failed_rule_ids"].append(rule_id)
                log.error("alert rule failed; rolled back, rule stays armed, continuing with the next rule",
                          extra={"rule_id": rule_id, "error": f"{type(exc.orig).__name__}: {exc.orig}"})
            continue
        db.session.commit()
    if include_subjects:
        from platform_app.core.alerts.subjects import evaluate_subject_rules
        sub = evaluate_subject_rules(now=now)
        for key in ("rules", "fired", "duplicates", "rearmed", "held", "no_data", "failed"):
            out[key] += sub[key]
        out["failed_rule_ids"].extend(sub["failed_rule_ids"])
        out["baselined"] = sub["baselined"]
        out["unchanged"] = sub["unchanged"]
    log.log(logging.WARNING if out["failed"] else logging.INFO, "alerts evaluated", extra={"alerts": out})
    return out


def enqueue_evaluation(series_ids, *, trigger: str = "refresh"):
    """Enqueue an `evaluate_alerts` job for these series when any enabled rule watches them.
    Returns the Job or None. Called after a data refresh writes new observations."""
    from platform_app.core.jobs import enqueue
    from platform_app.core.models import AlertRule
    ids = sorted({int(s) for s in series_ids if s is not None})
    if not ids:
        return None
    has_rules = db.session.execute(db.select(AlertRule.id).where(
        AlertRule.enabled.is_(True), AlertRule.series_id.in_(ids)).limit(1)).first()
    if not has_rules:
        return None
    return enqueue("evaluate_alerts", series_ids=ids, trigger=trigger)


def enqueue_daily_alerts(today: str | None = None):
    """Queue one full evaluation for today (series rules and thesis/task rules).

    The nightly scheduler calls this so task due dates are checked even when no series
    was refreshed. A second call the same day returns the existing job. ``today`` is the
    local date (ISO) in DISPLAY_TZ; default: now (``flask jobs tick`` passes its own)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from flask import current_app

    from platform_app.core.jobs import enqueue
    today = today or datetime.now(ZoneInfo(current_app.config["DISPLAY_TZ"])).date().isoformat()
    return enqueue("evaluate_alerts", trigger="nightly", dedupe_key=f"evaluate_alerts:nightly:{today}")
