"""Thesis signal and task due rules.

Apps register checkers in apps/<name>/alerts.py (CHECKS, CHOICES, LABELS, VERIFIERS,
and an optional series_url). Core never imports an app. The evaluator records one
subject_alert_events row per event_key and an inbox notification that links to the source.
"""
import logging

from sqlalchemy.exc import IntegrityError

from platform_app.core.extensions import db
from platform_app.core.models.alert import SUBJECT_KINDS
from platform_app.core.numbers import parse_int
from platform_app.core.utils import display_today, utcnow

log = logging.getLogger("platform.alerts")

SUBJECT_DEDUPE = "uq_subject_alert_events_rule_id"
# Row ids from a form are bounded to a 32-bit integer column, so a huge id is a form error
# and never reaches Postgres as an out-of-range DataError.
MAX_ROW_ID = 2 ** 31 - 1
_SQLITE_DEDUPE = "UNIQUE constraint failed: subject_alert_events.rule_id, subject_alert_events.event_key"


def _modules():
    from platform_app.core import registry
    mods = []
    for name in registry.enabled_names():
        mods.extend(registry.import_submodules(name, "alerts"))
    return mods


def _mapped(attr: str) -> dict:
    out = {}
    for mod in _modules():
        out.update(getattr(mod, attr, None) or {})
    return out


def series_source_url(workspace_id: int, series_id: int) -> str:
    """First enabled app that can point this series at one of its rows, else the rules page."""
    for mod in _modules():
        fn = getattr(mod, "series_url", None)
        if fn is None:
            continue
        url = fn(workspace_id, series_id)
        if url:
            return url
    return "/alerts/"


def subject_choices() -> dict:
    """kind -> [(value, label), ...] for the rule form. Empty when that app is disabled."""
    return {kind: fn() for kind, fn in _mapped("CHOICES").items()}


def subject_target(rule) -> str:
    fn = _mapped("LABELS").get(rule.kind)
    return fn(rule) if fn else (rule.condition_text or rule.kind)


def _verify(kind: str, subject_id, workspace_id: int) -> None:
    fn = _mapped("VERIFIERS").get(kind)
    if fn is None:
        raise ValueError(f"kind must be one of {', '.join(SUBJECT_KINDS)}")
    if not fn(subject_id, workspace_id):
        raise ValueError("That item is not in this workspace")


def _row_id(value) -> int:
    """A positive row id that fits the integer column, or ValueError for the form."""
    return parse_int(value, min=1, max=MAX_ROW_ID, field="item")


def validate_subject(kind: str, subject_id, window_days, *, workspace_id: int):
    """Normalize a thesis or task rule, or raise ValueError for the form."""
    from platform_app.core.alerts.rules import MAX_WINDOW_DAYS
    if kind not in SUBJECT_KINDS:
        raise ValueError(f"kind must be one of {', '.join(SUBJECT_KINDS)}")
    if kind == "thesis_signal":
        if subject_id in (None, ""):
            raise ValueError("Pick a thesis")
        subject_id = _row_id(subject_id)
        _verify(kind, subject_id, workspace_id)
        return kind, subject_id, None
    if window_days in (None, ""):
        raise ValueError("window_days is how many days ahead counts as due soon")
    window_days = parse_int(window_days, field="window_days")
    if not 0 <= window_days <= MAX_WINDOW_DAYS:
        raise ValueError(f"window_days must be between 0 and {MAX_WINDOW_DAYS}")
    if subject_id in (None, ""):
        subject_id = None
    else:
        subject_id = _row_id(subject_id)
    _verify(kind, subject_id, workspace_id)
    return kind, subject_id, window_days


def _is_dedupe(exc: IntegrityError) -> bool:
    orig = getattr(exc, "orig", None)
    diag = getattr(orig, "diag", None)
    if diag is not None:
        return getattr(orig, "sqlstate", None) == "23505" and diag.constraint_name == SUBJECT_DEDUPE
    return _SQLITE_DEDUPE in str(orig)


def _member_user_ids(workspace_id: int) -> list[int]:
    from platform_app.core.models import Membership, User
    return list(db.session.execute(
        db.select(Membership.user_id).join(User, User.id == Membership.user_id)
        .where(Membership.workspace_id == workspace_id, User.active.is_(True))
        .order_by(Membership.user_id)).scalars())


def _record_hit(rule, hit: dict, now, *, baseline=None, fire_seq=None) -> bool:
    """Insert one subject event and inbox rows. False when event_key already exists.

    On a duplicate the baseline still advances, so the same transition is not retried."""
    from platform_app.core.models import Notification, SubjectAlertEvent, SubjectAlertRule
    exists = db.session.execute(db.select(SubjectAlertEvent.id).filter_by(
        rule_id=rule.id, event_key=hit["event_key"])).first()
    if exists:
        if baseline is not None:
            rule.baseline = baseline
        rule.last_evaluated_at = now
        db.session.commit()
        return False
    if baseline is not None:
        rule.baseline = baseline
    if fire_seq is not None:
        rule.fire_seq = fire_seq
    rule.last_evaluated_at = now
    rule.last_fired_at = now
    rule.armed = True
    ev = SubjectAlertEvent(workspace_id=rule.workspace_id, rule_id=rule.id, event_key=hit["event_key"],
                           message=(hit.get("body") or "")[:500], url=hit.get("url"), created_at=now)
    db.session.add(ev)
    try:
        db.session.flush()
        for uid in _member_user_ids(rule.workspace_id):
            db.session.add(Notification(
                workspace_id=rule.workspace_id, user_id=uid, kind="alert",
                title=(hit.get("title") or "Alert")[:200], body=hit.get("body") or "",
                url=hit.get("url"), subject_event_id=ev.id, created_at=now))
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        if not _is_dedupe(exc):
            raise
        fresh = db.session.get(SubjectAlertRule, rule.id)
        if fresh is not None and baseline is not None:
            fresh.baseline = baseline
            fresh.last_evaluated_at = now
            db.session.commit()
        return False
    log.info("subject alert fired", extra={"rule_id": rule.id, "kind": rule.kind,
                                           "event_key": hit["event_key"]})
    return True


def evaluate_subject_rules(*, rule_ids=None, now=None, today=None) -> dict:
    """Evaluate enabled thesis and task rules. Each rule commits on its own."""
    from platform_app.core.models import SubjectAlertRule
    now = now or utcnow()
    today = today or display_today(now)  # due dates are the owner's calendar day, not UTC
    checks = _mapped("CHECKS")
    stmt = db.select(SubjectAlertRule.id).where(SubjectAlertRule.enabled.is_(True)).order_by(SubjectAlertRule.id)
    if rule_ids is not None:
        stmt = stmt.where(SubjectAlertRule.id.in_([int(i) for i in rule_ids]))
    ids = list(db.session.execute(stmt).scalars())
    out = {"rules": len(ids), "fired": 0, "duplicates": 0, "rearmed": 0, "held": 0, "no_data": 0,
           "unchanged": 0, "baselined": 0, "failed": 0, "failed_rule_ids": []}
    for rule_id in ids:
        rule = db.session.get(SubjectAlertRule, rule_id)
        if rule is None or not rule.enabled:
            continue
        fn = checks.get(rule.kind)
        if fn is None:
            out["no_data"] += 1
            rule.last_evaluated_at = now
            db.session.commit()
            continue
        try:
            result = fn(rule, today=today)
            state = result.get("state")
            if state == "baseline":
                rule.baseline = result.get("baseline")
                rule.last_evaluated_at = now
                db.session.commit()
                out["baselined"] += 1
                continue
            if state == "no_data":
                rule.last_evaluated_at = now
                db.session.commit()
                out["no_data"] += 1
                continue
            hits = result.get("hits") or []
            if state == "clear" or not hits:
                rule.last_evaluated_at = now
                db.session.commit()
                out["unchanged"] += 1
                continue
            for hit in hits:
                try:
                    fired = _record_hit(rule, hit, now, baseline=result.get("baseline"),
                                        fire_seq=result.get("fire_seq"))
                except IntegrityError as exc:
                    db.session.rollback()
                    out["failed"] += 1
                    out["failed_rule_ids"].append(rule_id)
                    log.error("subject alert rule failed", extra={"rule_id": rule_id, "error": str(exc.orig)})
                    break
                rule = db.session.get(SubjectAlertRule, rule_id)
                out["fired" if fired else "duplicates"] += 1
        except IntegrityError as exc:
            db.session.rollback()
            out["failed"] += 1
            out["failed_rule_ids"].append(rule_id)
            log.error("subject alert rule failed", extra={"rule_id": rule_id, "error": str(exc.orig)})
    return out
