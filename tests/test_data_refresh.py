"""Refreshing series through connectors, ingest runs, schedules, jobs and `flask data` (offline)."""
from datetime import date, timedelta

import pytest

from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.data.refresh import DataError, add_series, find_series, refresh_series
from platform_app.core.data.schedules import enqueue_due, format_interval, parse_interval, set_schedule
from platform_app.core.jobs import enqueue, run_pending
from platform_app.core.models import IngestRun, Job, Observation, Series
from platform_app.core.utils import utcnow
from tests.data_helpers import offline_fred


def _obs_count(db, s):
    return db.session.execute(db.select(db.func.count(Observation.id)).filter_by(series_id=s.id)).scalar()


def test_without_key_series_can_be_added_and_refresh_reports_not_configured(app, db):
    app.extensions["connector_transport"] = FakeTransport()  # any request would fail the test
    s, created, note = add_series("fred", "DGS10")
    assert created and s.title == "DGS10" and "set FRED_API_KEY" in note
    run = refresh_series(s, trigger="cli", raise_errors=True)  # not configured never raises
    assert run.status == "not_configured" and "FRED_API_KEY" in run.error
    assert run.http_requests == 0 and run.finished_at is not None
    assert _obs_count(db, s) == 0


def test_add_and_refresh_with_recorded_responses(app, db):
    fake = offline_fred(app)
    s, created, note = add_series("fred", "DGS10")
    assert created and note is None and s.units == "Percent" and s.frequency == "Daily"
    run = refresh_series(s, trigger="cli")
    assert (run.status, run.rows_fetched, run.rows_upserted) == ("ok", 5, 5)
    assert run.since is None and run.http_requests == 1 and s.last_fetched is not None
    assert _obs_count(db, s) == 5
    # second run: only recent history (lookback), nothing changes
    run2 = refresh_series(s, trigger="cli")
    assert (run2.status, run2.rows_upserted) == ("ok", 0)
    assert run2.since == date(2026, 10, 2) - timedelta(days=90)
    assert fake.calls[-1][2]["observation_start"] == run2.since.isoformat()
    assert add_series("fred", "DGS10")[1] is False  # idempotent add


def test_add_series_rejects_unknown_connector_and_series(app):
    offline_fred(app).add("/fred/series", status=400,
                          json_body={"error_code": 400, "error_message": "Bad Request.  The series does not exist."})
    with pytest.raises(KeyError, match="Unknown connector"):
        add_series("nope", "X")
    from platform_app.core.connectors import NotFound
    with pytest.raises(NotFound):
        add_series("fred", "NOPE")
    with pytest.raises(DataError):
        add_series("fred", " ")


def test_failed_refresh_is_logged_and_job_retries(app, db):
    s, _, _ = add_series("fred", "DGS10", fetch_metadata=False)
    app.config["FRED_API_KEY"] = "fake-fred-key"
    fake = FakeTransport().add("/fred/series", status=503)
    app.extensions["connector_transport"] = fake
    app.extensions["connector_sleep"] = fake.sleep
    run = refresh_series(s)
    assert run.status == "error" and "HTTP 503" in run.error and "fake-fred-key" not in run.error
    assert run.http_requests == 4  # 1 + CONNECTOR_MAX_RETRIES
    j = enqueue("refresh_series", series_id=s.id)
    assert run_pending() == 1
    db.session.refresh(j)
    assert j.status == "queued" and "ingest run" in j.error  # queue backoff will retry
    last = db.session.execute(db.select(IngestRun).order_by(IngestRun.id.desc())).scalar()
    assert last.job_id == j.id and last.trigger == "job" and last.status == "error"


def test_job_refresh_succeeds(app, db):
    offline_fred(app)
    s, _, _ = add_series("fred", "DGS10")
    j = enqueue("refresh_series", series_id=s.id)
    run_pending()
    db.session.refresh(j)
    assert j.status == "done" and j.result["status"] == "ok" and j.result["rows_upserted"] == 5
    missing = enqueue("refresh_series", series_id=999)
    run_pending()
    db.session.refresh(missing)
    assert missing.result == {"skipped": "series 999 not found"}


def test_intervals():
    assert parse_interval("6h") == 21600 and parse_interval("1d") == 86400 and parse_interval(120) == 120
    assert parse_interval("90") == 90 and parse_interval("2w") == 1209600
    for bad in ("", "5x", "30s", 10):
        with pytest.raises(ValueError):
            parse_interval(bad)
    assert format_interval(86400) == "1d" and format_interval(5400) == "90m" and format_interval(61) == "61s"


def test_schedule_enqueues_once_per_due_time(app, db):
    s, _, _ = add_series("fred", "DGS10", fetch_metadata=False)
    sched = set_schedule(s, "6h")
    jobs = enqueue_due()
    assert len(jobs) == 1 and jobs[0].payload == {"series_id": s.id, "trigger": "schedule"}
    assert enqueue_due() == []  # not due again until next_run_at
    db.session.refresh(sched)
    assert sched.next_run_at > utcnow() + timedelta(hours=5)
    later = enqueue_due(now=utcnow() + timedelta(hours=7))
    assert len(later) == 1 and later[0].id != jobs[0].id
    set_schedule(s, "6h", enabled=False)
    assert enqueue_due(now=utcnow() + timedelta(days=2)) == []
    assert db.session.execute(db.select(db.func.count(Job.id)).filter_by(name="refresh_series")).scalar() == 2


def test_scheduled_refresh_end_to_end(app, db):
    offline_fred(app)
    s, _, _ = add_series("fred", "DGS10")
    set_schedule(s, "1d")
    from platform_app.core.data.tasks import enqueue_due_refreshes
    assert enqueue_due_refreshes() == {"enqueued": 1}
    run_pending()
    run = db.session.execute(db.select(IngestRun)).scalar()
    assert run.trigger == "schedule" and run.status == "ok" and run.job_id is not None


def test_find_series(app, db):
    a = Series(source="fred", external_id="X1", title="a")
    b = Series(source="other", external_id="X1", title="b")
    db.session.add_all([a, b])
    db.session.commit()
    assert find_series(str(a.id)) is a and find_series("other:X1") is b and find_series("nope") is None
    with pytest.raises(DataError, match="several sources"):
        find_series("X1")


def test_unknown_series_at_source_is_not_retried(app, db):
    s, _, _ = add_series("fred", "NOPE", fetch_metadata=False)
    offline_fred(app).add("/fred/series", status=400, params={"series_id": "NOPE"},
                          json_body={"error_code": 400, "error_message": "Bad Request.  The series does not exist."})
    j = enqueue("refresh_series", series_id=s.id)
    run_pending()
    db.session.refresh(j)
    assert j.status == "done" and j.result["status"] == "error" and "does not exist" in j.result["message"]


def test_health_reports_last_ingest(app, client, db):
    body = client.get("/health").json
    assert body["checks"]["data"] == {"series": 0, "last_ingest": None, "errors_24h": 0}
    s, _, _ = add_series("fred", "DGS10", fetch_metadata=False)
    refresh_series(s)
    data = client.get("/health").json["checks"]["data"]
    assert data["series"] == 1 and data["last_ingest"]["status"] == "not_configured"
    assert data["last_ingest"]["series"] == "fred:DGS10" and data["errors_24h"] == 0
