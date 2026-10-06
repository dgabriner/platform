from datetime import timedelta

from platform_app.core.jobs import TASKS, build_scheduler, enqueue, run_pending, schedule_nightly
from platform_app.apps.demo.models import Greeting
from platform_app.core.models import Job
from platform_app.core.utils import utcnow


def test_tasks_registered():
    assert {"welcome_email", "greeting_posted", "nightly_digest"} <= set(TASKS)


def test_enqueue_and_run(db, driver):
    j = enqueue("welcome_email", user_id=driver.id)
    assert j.status == "queued"
    assert run_pending() == 1
    db.session.refresh(j)
    assert j.status == "done" and j.result["sent_to"] == driver.email and j.attempts == 1


def test_creating_greeting_enqueues_job(client, db, driver, token_for):
    client.post("/api/v1/greetings", json={"name": "a", "message": "one two three"}, headers=token_for(driver))
    j = db.session.execute(db.select(Job).filter_by(name="greeting_posted")).scalar()
    assert j is not None
    run_pending()
    db.session.refresh(j)
    assert j.result["words"] == 3


def test_signup_enqueues_welcome(app, client, db):
    app.config["SIGNUP_MODE"] = "open"
    client.post("/signup", data={"email": "w@test.local", "password": "longenough"})
    assert db.session.execute(db.select(Job).filter_by(name="welcome_email")).scalar()


def test_future_jobs_wait(db):
    enqueue("nightly_digest", run_at=utcnow() + timedelta(hours=1))
    assert run_pending() == 0


def test_retry_then_fail(db, monkeypatch):
    alerts = []
    monkeypatch.setattr("platform_app.core.observability.alert", lambda *a, **k: alerts.append(a), raising=False)
    j = enqueue("always_fails", max_attempts=2)
    run_pending()
    db.session.refresh(j)
    assert j.status == "queued" and j.attempts == 1 and "always fails" in j.error
    j.run_at = utcnow()
    db.session.commit()
    run_pending()
    db.session.refresh(j)
    assert j.status == "failed" and j.attempts == 2
    assert alerts


def test_nightly_is_deduplicated_and_runs(db):
    db.session.add(Greeting(name="n", message="m"))
    old = Job(name="greeting_posted", status="done", finished_at=utcnow() - timedelta(days=60))
    db.session.add(old)
    db.session.commit()
    a = schedule_nightly()
    b = schedule_nightly()
    assert a.id == b.id
    run_pending()
    db.session.refresh(a)
    assert a.result == {"new_greetings_24h": 1, "total_greetings": 1, "pruned_jobs": 1}


def test_scheduler_has_poll_and_nightly(app):
    sched = build_scheduler(app)
    ids = {j.id for j in sched.get_jobs()}
    assert ids == {"poll-queue", "data-schedules", "nightly-digest"}


def test_admin_jobs_view(client, login, owner):
    enqueue("nightly_digest")
    login(owner)
    r = client.get("/admin/admin_jobs/")
    assert r.status_code == 200 and b"nightly_digest" in r.data
