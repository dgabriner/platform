"""P3.2: a non-dedupe IntegrityError on one rule is logged at error level with the rule id,
rolls back only that rule (still armed, no event) and the run goes on with the next rule. The
evaluate_alerts job records the counts in its result and fails so the job system retries it;
`flask alerts evaluate` exits 1."""
import logging

import pytest

from platform_app.core.alerts import evaluator
from platform_app.core.alerts.evaluator import evaluate_alerts
from platform_app.core.jobs import enqueue, run_pending
from platform_app.core.models import AlertRule, Job, Notification
from tests.alerts_helpers import events_of, make_rule, make_series


@pytest.fixture()
def one_bad_one_good(db, make_workspace, make_user, monkeypatch):
    """Rule `bad` (workspace bad-ws) fails its notification foreign key; rule `good` (default
    workspace, created second so it is evaluated after `bad`) is fine."""
    from platform_app.core.workspaces import ensure_default_workspace
    bad_ws = make_workspace("bad-ws")
    good_user = make_user("good@test.local", "member")
    s = make_series(points=[(0, 11.0)])
    bad = make_rule(s, "above", 10, workspace=bad_ws, name="bad")
    good = make_rule(s, "above", 10, workspace=ensure_default_workspace(), name="good")
    assert bad.id < good.id
    real = evaluator._member_user_ids
    # Fault injection: only bad-ws gets a notification for a user id that does not exist.
    monkeypatch.setattr(evaluator, "_member_user_ids",
                        lambda ws_id: [999999] if ws_id == bad_ws.id else real(ws_id))
    return {"bad": bad.id, "good": good.id, "good_user": good_user.id}


def test_failed_rule_does_not_block_the_next_rule(app, db, one_bad_one_good, caplog):
    w = one_bad_one_good
    with caplog.at_level(logging.ERROR, logger="platform.alerts"):
        out = evaluate_alerts()
    assert (out["fired"], out["failed"], out["failed_rule_ids"]) == (1, 1, [w["bad"]])
    errors = [r for r in caplog.records if r.levelno == logging.ERROR and r.name == "platform.alerts"]
    assert [getattr(r, "rule_id", None) for r in errors] == [w["bad"]]
    db.session.expire_all()
    bad, good = db.session.get(AlertRule, w["bad"]), db.session.get(AlertRule, w["good"])
    assert bad.armed is True and bad.last_fired_at is None and events_of(bad) == []
    assert good.armed is False and len(events_of(good)) == 1
    notes = db.session.execute(db.select(Notification)).scalars().all()
    assert [(n.user_id, n.alert_event_id) for n in notes] == [(w["good_user"], events_of(good)[0].id)]


def test_job_reports_failed_rules_and_retries(app, db, one_bad_one_good):
    w = one_bad_one_good
    j = enqueue("evaluate_alerts", trigger="test", max_attempts=2)
    assert run_pending() == 1
    db.session.expire_all()
    j = db.session.get(Job, j.id)
    assert j.status == "queued" and j.attempts == 1                      # failed, will retry
    assert j.result["failed"] == 1 and j.result["failed_rule_ids"] == [w["bad"]] and j.result["fired"] == 1
    assert "1 of 2 alert rules failed" in j.error and str(w["bad"]) in j.error
    # the retry only touches what is left: the good rule is deduped, the bad one fails again
    j.run_at = j.created_at
    db.session.commit()
    assert run_pending() == 1
    db.session.expire_all()
    j = db.session.get(Job, j.id)
    assert j.status == "failed" and j.attempts == 2
    assert (j.result["fired"], j.result["held"], j.result["failed"]) == (0, 1, 1)
    assert len(events_of(db.session.get(AlertRule, w["good"]))) == 1


def test_job_without_failures_is_done(app, db):
    make_rule(make_series(points=[(0, 11.0)]), "above", 10)
    j = enqueue("evaluate_alerts", trigger="test")
    run_pending()
    db.session.expire_all()
    j = db.session.get(Job, j.id)
    assert j.status == "done" and j.result["fired"] == 1 and j.result["failed"] == 0


def test_cli_exits_1_when_a_rule_failed(app, db, one_bad_one_good):
    r = app.test_cli_runner().invoke(args=["alerts", "evaluate"])
    assert r.exit_code == 1
    assert "1 fired" in r.output and "1 failed" in r.output and str(one_bad_one_good["bad"]) in r.output
