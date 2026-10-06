"""P3.1: the evaluator treats only the alert_events (rule_id, observation_date) unique key as
"already recorded". Any other IntegrityError leaves the rule armed with no event (forced
foreign key failure); since P3.2 the run counts it as failed and continues. Two workers racing on the same rule on Postgres record exactly
one event."""
import threading
import time

import pytest
from sqlalchemy.exc import IntegrityError

from platform_app.core.alerts import evaluator
from platform_app.core.alerts.evaluator import evaluate_alerts, is_dedupe_violation
from platform_app.core.models import AlertEvent, AlertRule, Notification
from tests.alerts_helpers import D0, events_of, make_rule, make_series


def _event(rule, **kw):
    values = dict(workspace_id=rule.workspace_id, rule_id=rule.id, series_id=rule.series_id,
                  observation_date=D0, value=1.0, message="m")
    values.update(kw)
    return AlertEvent(**values)


def _integrity_error(db, obj) -> IntegrityError:
    db.session.add(obj)
    with pytest.raises(IntegrityError) as info:
        db.session.flush()
    db.session.rollback()
    return info.value


def test_is_dedupe_violation_matches_only_the_rule_date_key(app, db):
    rule = make_rule(make_series(points=[(0, 11.0)]), "above", 10)
    db.session.add(_event(rule))
    db.session.commit()
    rule = db.session.get(AlertRule, rule.id)
    assert is_dedupe_violation(_integrity_error(db, _event(rule)))                       # same rule and date
    rule = db.session.get(AlertRule, rule.id)
    assert not is_dedupe_violation(_integrity_error(db, _event(rule, rule_id=999999)))   # foreign key
    rule = db.session.get(AlertRule, rule.id)
    assert not is_dedupe_violation(_integrity_error(db, _event(rule, value=None)))       # NOT NULL


def test_other_integrity_error_is_counted_and_rule_stays_armed(app, db, member, monkeypatch):
    s = make_series(points=[(0, 11.0)])
    rule = make_rule(s, "above", 10)
    # Fault injection: a notification for a user id that does not exist fails its foreign key.
    monkeypatch.setattr(evaluator, "_member_user_ids", lambda workspace_id: [member.id, 999999])
    out = evaluate_alerts()     # P3.2: counted as failed, the run is not aborted
    assert (out["failed"], out["failed_rule_ids"], out["fired"]) == (1, [rule.id], 0)
    db.session.expire_all()
    rule = db.session.get(AlertRule, rule.id)
    assert rule.armed is True and rule.last_fired_at is None
    assert events_of(rule) == []
    assert db.session.execute(db.select(Notification)).first() is None
    # once the fault is gone the same observation fires normally
    monkeypatch.undo()
    assert evaluate_alerts()["fired"] == 1
    assert len(events_of(rule)) == 1


def _pg_only(db):
    if db.engine.dialect.name != "postgresql":
        pytest.skip("Postgres only: the in-memory SQLite test database is one shared connection, so two "
                    "concurrent evaluators cannot be simulated (SQLite runs a single worker)")


def test_two_workers_racing_on_postgres_record_exactly_one_event(app, db, member, monkeypatch):
    """Two threads, each with its own session and connection, evaluate the same armed rule at
    the same moment and pause before inserting the event. The first to update the rule row
    holds its lock until commit; the second then finds the event (or, if it got past the
    check, hits the unique key). Either way: one event, one notification per member."""
    _pg_only(db)
    s = make_series(points=[(0, 11.0)])
    rule_id = make_rule(s, "above", 10).id
    real_message = evaluator._message

    def slow_message(*args, **kwargs):   # _fire calls this right before the insert
        time.sleep(0.3)
        return real_message(*args, **kwargs)

    monkeypatch.setattr(evaluator, "_message", slow_message)
    start = threading.Barrier(2, timeout=20)
    results, errors = [], []

    def worker():
        with app.app_context():
            try:
                start.wait()
                results.append(evaluate_alerts())
            except Exception as exc:  # noqa: BLE001  (reported by the assert below)
                errors.append(exc)
            finally:
                db.session.remove()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not any(t.is_alive() for t in threads)
    assert errors == []
    assert sorted((r["fired"], r["duplicates"]) for r in results) == [(0, 1), (1, 0)]
    db.session.expire_all()
    [ev] = db.session.execute(db.select(AlertEvent).filter_by(rule_id=rule_id)).scalars().all()
    notes = db.session.execute(db.select(Notification)).scalars().all()
    assert [(n.user_id, n.alert_event_id) for n in notes] == [(member.id, ev.id)]
    assert db.session.get(AlertRule, rule_id).armed is False


def test_insert_losing_to_a_committed_event_on_postgres_is_a_duplicate(app, db, member, monkeypatch):
    """The unique-key backstop: another worker commits the same (rule, date) event after this
    evaluator's "already recorded?" check and before its insert. The insert fails on
    uq_alert_events_rule_id, which is caught: one event (the other worker's), no notification
    from this evaluator, the rule disarmed."""
    _pg_only(db)
    from sqlalchemy import insert
    s = make_series(points=[(0, 11.0)])
    rule = make_rule(s, "above", 10)
    rule_id, ws_id, series_id = rule.id, rule.workspace_id, rule.series_id
    real_message = evaluator._message
    engine = db.engine

    def other_worker_wins(*args, **kwargs):
        with engine.begin() as conn:   # its own connection and transaction, committed now
            conn.execute(insert(AlertEvent.__table__).values(
                workspace_id=ws_id, rule_id=rule_id, series_id=series_id, observation_date=D0, value=11.0,
                message="other worker", created_at=D0))
        return real_message(*args, **kwargs)

    monkeypatch.setattr(evaluator, "_message", other_worker_wins)
    out = evaluate_alerts()
    assert (out["fired"], out["duplicates"]) == (0, 1)
    db.session.expire_all()
    assert [e.message for e in events_of(db.session.get(AlertRule, rule_id))] == ["other worker"]
    assert db.session.execute(db.select(Notification)).first() is None
    assert db.session.get(AlertRule, rule_id).armed is False
