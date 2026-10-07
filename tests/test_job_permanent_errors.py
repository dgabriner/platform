"""A refresh_series job that hits a connector PermanentError ends without retries.

Transient failures (HTTP 503 and similar) still go back to the queue: see
tests/test_data_refresh.py::test_failed_refresh_is_logged_and_job_retries."""
import pytest

from platform_app.core.connectors import PermanentError
from platform_app.core.connectors.http import BodyTooLarge
from platform_app.core.connectors.pinksheet import PinkSheetConnector
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.data.refresh import DataError, add_series, refresh_series
from platform_app.core.jobs import enqueue, run_pending
from platform_app.core.models import IngestRun

PATH = "/en/doc/pinksheet/CMO-Historical-Data-Monthly.xlsx"
URL = f"https://thedocs.worldbank.org{PATH}"


def _pink(app, body):
    app.config["PINKSHEET_WORKBOOK_URL"] = URL
    t = FakeTransport().add(PATH, body=body)
    app.extensions["connector_transport"] = t
    app.extensions["connector_sleep"] = t.sleep
    s, _, _ = add_series("pinksheet", "COCOA", fetch_metadata=False)
    return s, t


def _job_ends_failed_once(db, s):
    j = enqueue("refresh_series", series_id=s.id)
    assert run_pending() == 1
    db.session.refresh(j)
    assert j.status == "failed", (j.status, j.error)       # not "queued" for a retry
    assert j.attempts == 1 and j.finished_at is not None
    assert run_pending() == 0                               # nothing left to run
    db.session.refresh(j)
    assert j.attempts == 1
    return j


def test_unreadable_workbook_job_fails_without_retry(app, db):
    s, t = _pink(app, b"PK\x03\x04 definitely not a workbook")
    j = _job_ends_failed_once(db, s)
    assert "unreadable workbook" in j.error
    assert len(t.calls) == 1
    last = db.session.execute(db.select(IngestRun).order_by(IngestRun.id.desc())).scalar()
    assert last.job_id == j.id and last.status == "error"


def test_oversized_body_job_fails_without_retry(app, db, monkeypatch):
    monkeypatch.setattr(PinkSheetConnector, "max_body_bytes", 1000)
    s, t = _pink(app, b"x" * 5000)
    j = _job_ends_failed_once(db, s)
    assert "BodyTooLarge" in j.error or "too large" in j.error
    assert len(t.calls) == 1


def test_refresh_marks_permanent_failures_not_retryable(app, db):
    s, _ = _pink(app, b"not a zip")
    with pytest.raises(DataError) as exc:
        refresh_series(s, raise_errors=True)
    assert exc.value.retryable is False
    assert issubclass(BodyTooLarge, PermanentError) and PermanentError.retryable is False
