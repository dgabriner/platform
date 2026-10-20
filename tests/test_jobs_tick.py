"""`flask jobs tick`: one cron pass (schedules, nightly once per local day, due jobs). Offline."""
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

from platform_app import create_app
from platform_app.core.data.refresh import add_series
from platform_app.core.data.schedules import set_schedule
from platform_app.core.extensions import db as _db
from platform_app.core.jobs import TASKS, enqueue, tick
from platform_app.core.models import IngestRun, Job
from platform_app.core.workspaces import ensure_default_workspace
from tests.data_helpers import offline_fred

LA = ZoneInfo("America/Los_Angeles")


def _at(day, hh, mm=0):
    return datetime(2026, 10, day, hh, mm, tzinfo=LA)


def _count(db, name):
    return db.session.execute(db.select(db.func.count(Job.id)).filter_by(name=name)).scalar()


def test_tick_enqueues_nightly_once_per_local_day(app, db):
    app.config.update(DISPLAY_TZ="America/Los_Angeles", NIGHTLY_HOUR=2)
    early = tick(_at(19, 1, 45))
    assert early["nightly"] == "not_due" and early["alerts"] == "not_due"
    assert _count(db, "nightly_digest") == 0 and _count(db, "evaluate_alerts") == 0
    first = tick(_at(19, 2, 0))
    assert first["nightly"] == "queued" and first["alerts"] == "queued" and first["errors"] == []
    # 23:45 in Los Angeles is already the 20th in UTC: still the same local day.
    for when in (_at(19, 2, 15), _at(19, 23, 45)):
        again = tick(when)
        assert again["nightly"] == "exists" and again["alerts"] == "exists"
    digests = db.session.execute(db.select(Job).filter_by(name="nightly_digest")).scalars().all()
    assert [j.dedupe_key for j in digests] == ["nightly_digest:2026-10-19"]
    assert digests[0].status == "done"  # the same tick ran it
    alerts = db.session.execute(db.select(Job.dedupe_key).filter_by(name="evaluate_alerts")).scalars().all()
    assert alerts == ["evaluate_alerts:nightly:2026-10-19"]
    assert tick(_at(20, 1, 59))["nightly"] == "not_due" and _count(db, "nightly_digest") == 1
    assert tick(_at(20, 2, 0))["nightly"] == "queued"
    keys = sorted(db.session.execute(db.select(Job.dedupe_key).filter_by(name="nightly_digest")).scalars())
    assert keys == ["nightly_digest:2026-10-19", "nightly_digest:2026-10-20"]


def test_tick_runs_a_due_schedule(app, db):
    app.config.update(DISPLAY_TZ="America/Los_Angeles", NIGHTLY_HOUR=2)
    offline_fred(app)  # recorded fixtures; any other request fails the test
    s, _, _ = add_series("fred", "DGS10")
    set_schedule(s, "1d")  # a new schedule is due at once (next_run_at = now)
    out = tick()
    assert out["refreshes"] == 1 and out["ran"] >= 1 and out["errors"] == []
    job = db.session.execute(db.select(Job).filter_by(name="refresh_series")).scalar_one()
    assert job.status == "done"
    run = db.session.execute(db.select(IngestRun)).scalar_one()
    assert run.trigger == "schedule" and run.status == "ok" and run.job_id == job.id
    assert tick()["refreshes"] == 0  # not due again for a day


def test_two_ticks_at_once_never_run_a_job_twice(tmp_path, monkeypatch):
    """Tick 2 starts (own thread, own session) while tick 1 is inside job A on one SQLite file."""
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'tick.db'}",
                                 "DISPLAY_TZ": "America/Los_Angeles", "NIGHTLY_HOUR": 2})
    runs, second = [], {}

    def probe(tag, spawn=False):
        runs.append(tag)
        if spawn and "out" not in second:
            second["out"] = None

            def other():
                with app.app_context():
                    try:
                        second["out"] = tick(_at(19, 1, 0))
                    finally:
                        _db.session.remove()
            t = threading.Thread(target=other)
            t.start()
            t.join(30)
            assert not t.is_alive()
        return {"tag": tag}

    probe.__module__ = "platform_app.core.jobs.tasks"  # a core task for enabled_tasks()
    monkeypatch.setitem(TASKS, "tick_probe", probe)
    with app.app_context():
        _db.create_all()
        ensure_default_workspace()
        _db.session.commit()
        enqueue("tick_probe", tag="A", spawn=True)
        enqueue("tick_probe", tag="B")
        first = tick(_at(19, 1, 0))
        _db.session.remove()
        _db.drop_all()
    assert sorted(runs) == ["A", "B"], runs
    assert second["out"]["ran"] == 1 and first["ran"] == 1  # tick 2 took B; A ran only in tick 1


def test_cli_prints_one_line_and_exits_1_only_on_a_crash(app, db, monkeypatch):
    runner = app.test_cli_runner()
    failing = enqueue("always_fails")
    res = runner.invoke(args=["jobs", "tick"])
    assert res.exit_code == 0, res.output
    lines = res.output.strip().splitlines()
    assert len(lines) == 1 and lines[0].startswith("jobs tick: refreshes=0 ") and "errors=none" in lines[0]
    db.session.refresh(failing)
    assert failing.attempts == 1 and failing.status == "queued"  # it ran and will retry; not a crash

    def boom(**kwargs):
        raise RuntimeError("schedules table is broken")
    monkeypatch.setattr("platform_app.core.data.schedules.enqueue_due", boom)
    enqueue("welcome_email", user_id=999)
    res = runner.invoke(args=["jobs", "tick"])
    assert res.exit_code == 1
    line = res.stdout.strip().splitlines()
    assert len(line) == 1 and "errors=schedules" in line[0]
    assert res.stderr.strip() == "jobs tick: step schedules failed (RuntimeError); see the log"
    welcome = db.session.execute(db.select(Job).filter_by(name="welcome_email")).scalar_one()
    assert welcome.status == "done"  # the later steps still ran
