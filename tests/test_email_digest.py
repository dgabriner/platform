"""Email digest stays off unless the flag and SMTP settings are both present.

No test here can send real mail: root conftest replaces smtplib.SMTP, and the ``outbox``
fixture below replaces ``digest.smtp_send`` so the nightly job path is covered too.
"""
from datetime import datetime

import pytest

from platform_app.core.jobs import enqueue, run_pending
from platform_app.core.models import Notification
from platform_app.core.notify import digest
from platform_app.core.notify.digest import (
    digest_mode, pending_messages, run_email_digest, single_address, smtp_send as real_smtp_send)
from platform_app.core.utils import utcnow
from platform_app.core.workspaces import ensure_default_workspace


class _FakeSMTP:
    sent = []
    logins = []

    def __init__(self, host, port, timeout=None):
        self.host = host
        self.port = port

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        return None

    def login(self, user, password):
        _FakeSMTP.logins.append((user, password))

    def send_message(self, msg):
        _FakeSMTP.sent.append(msg)


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
    """Every digest send in this file lands here, including the nightly job's default sender."""
    box = []
    monkeypatch.setattr(digest, "smtp_send", lambda message, **_kw: box.append(message))
    _FakeSMTP.sent = []
    _FakeSMTP.logins = []
    return box


def _ready(app):
    app.config["ALERT_EMAIL_DIGEST"] = True
    app.config["ALERT_EMAIL_SMTP_HOST"] = "smtp.test"
    app.config["ALERT_EMAIL_SMTP_PORT"] = 587
    app.config["ALERT_EMAIL_FROM"] = "inbox@test.local"
    app.config["ALERT_EMAIL_SMTP_USER"] = "inbox@test.local"
    app.config["ALERT_EMAIL_SMTP_PASSWORD"] = "secret-not-in-body"
    app.config["ALERT_EMAIL_USE_TLS"] = True
    app.config["ALERT_EMAIL_BASE_URL"] = "https://hello.example/"


def _note(member, **kw):
    ws = ensure_default_workspace()
    kw.setdefault("kind", "alert")
    kw.setdefault("body", "")
    note = Notification(workspace_id=ws.id, user_id=member.id, **kw)
    from platform_app.core.extensions import db
    db.session.add(note)
    db.session.commit()
    return note


def _deliver(message):
    real_smtp_send(message, client_factory=_FakeSMTP)


def test_digest_is_off_by_default_and_nightly_result_is_unchanged(app, db, outbox):
    assert digest_mode() == "off"
    assert run_email_digest(send=lambda message: (_ for _ in ()).throw(AssertionError("sent"))) is None
    job = enqueue("nightly_digest", dedupe_key="digest-off")
    run_pending()
    db.session.refresh(job)
    assert job.result["pruned_jobs"] == 0
    assert "email_digest" not in job.result
    assert outbox == []


def test_flag_without_smtp_or_base_url_does_not_send(app, db, member, outbox):
    _note(member, title="Waiting")
    app.config["ALERT_EMAIL_DIGEST"] = True
    app.config["ALERT_EMAIL_SMTP_HOST"] = None
    app.config["ALERT_EMAIL_FROM"] = None
    assert digest_mode() == "unconfigured"
    out = run_email_digest()
    assert out["email_digest"] == "skipped" and out["sent"] == 0 and outbox == []
    app.config["ALERT_EMAIL_SMTP_HOST"] = "smtp.test"
    assert digest_mode() == "unconfigured"  # From is still missing
    app.config["ALERT_EMAIL_FROM"] = "inbox@test.local"
    assert digest_mode() == "unconfigured"  # base URL is still missing
    for bad in ("hello.example", "javascript:alert(1)", "https://bad host"):
        app.config["ALERT_EMAIL_BASE_URL"] = bad
        assert digest_mode() == "unconfigured", bad
    assert run_email_digest()["sent"] == 0 and outbox == []


def test_ready_digest_sends_absolute_links_and_hides_the_password(app, db, member):
    _ready(app)
    _note(member, title="Wheat up", body="crossed 8", url="/commodities/3")
    out = run_email_digest(send=_deliver)
    assert out == {"email_digest": "sent", "sent": 1, "failed": 0}
    assert len(_FakeSMTP.sent) == 1
    msg = _FakeSMTP.sent[0]
    raw = msg.as_string()
    assert msg["To"] == member.email and "," not in msg["To"]
    assert "Wheat up" in raw and "https://hello.example/commodities/3" in raw
    assert "Open the inbox: https://hello.example/notifications/" in raw
    assert "secret-not-in-body" not in raw
    assert _FakeSMTP.logins == [("inbox@test.local", "secret-not-in-body")]


def test_emailed_rows_are_not_sent_again(app, db, member, outbox):
    _ready(app)
    first = _note(member, title="First")
    assert run_email_digest()["sent"] == 1
    assert db.session.get(Notification, first.id).emailed_at is not None
    assert db.session.get(Notification, first.id).read_at is None  # still unread in the inbox
    assert run_email_digest() == {"email_digest": "empty", "sent": 0}
    _note(member, title="Second")
    assert run_email_digest()["sent"] == 1
    assert len(outbox) == 2
    assert "First" in outbox[0]["body"] and "First" not in outbox[1]["body"]
    assert "Second" in outbox[1]["body"]


def test_failed_send_is_not_marked_and_retries(app, db, member, monkeypatch):
    _ready(app)
    note = _note(member, title="Retry me")

    def boom(message):
        raise OSError("connection refused")

    assert run_email_digest(send=boom)["failed"] == 1
    assert db.session.get(Notification, note.id).emailed_at is None
    sent = []
    assert run_email_digest(send=sent.append)["sent"] == 1 and len(sent) == 1


def test_body_dates_use_display_tz(app, db, member, outbox):
    _ready(app)
    app.config["DISPLAY_TZ"] = "America/Los_Angeles"
    _note(member, title="Late", created_at=datetime(2026, 10, 2, 3, 30))  # 03:30 UTC
    run_email_digest()
    assert "(2026-10-01 20:30)" in outbox[0]["body"]


def test_relative_and_unsafe_links(app, db, member, outbox):
    _ready(app)
    _note(member, title="Proto", url="//evil.example/x")
    _note(member, title="Js", url="javascript:alert(1)")
    _note(member, title="Abs", url="https://other.example/y")
    run_email_digest()
    body = outbox[0]["body"]
    assert "evil.example" not in body and "javascript:" not in body
    assert "https://other.example/y" in body


@pytest.mark.parametrize("value", [
    "a@x.test, b@x.test", "a@x.test;b@x.test", "Name <a@x.test>", "a@x.test\r\nBcc: c@x.test",
    "a@x.test\nb@x.test", "", None, "no-at-sign", "a@@x.test", "a@localhost",
])
def test_single_address_refuses_lists_names_and_breaks(value):
    assert single_address(value) is None


def test_user_without_a_single_address_is_skipped(app, db, member, outbox):
    _ready(app)
    member.email = "a@x.test, b@x.test"
    db.session.commit()
    _note(member, title="Hidden")
    assert pending_messages() == []
    assert run_email_digest()["sent"] == 0 and outbox == []


def test_smtp_send_refuses_a_list_in_to(app, db):
    _ready(app)
    with pytest.raises(ValueError):
        real_smtp_send({"to": "a@x.test, b@x.test", "subject": "s", "body": "b"}, client_factory=_FakeSMTP)
    assert _FakeSMTP.sent == []


def test_pending_messages_skip_read_rows(app, db, member):
    _ready(app)
    note = _note(member, title="Old", url="/alerts/")
    note.read_at = utcnow()
    db.session.commit()
    assert pending_messages() == []


def test_send_failure_is_counted_and_nightly_still_finishes(app, db, member, monkeypatch, outbox):
    _ready(app)
    _note(member, title="X", body="y")

    def boom(message, **_kw):
        raise OSError("connection refused")

    out = run_email_digest(send=boom)
    assert out["sent"] == 0 and out["failed"] == 1 and out["email_digest"] == "partial"
    monkeypatch.setattr(digest, "smtp_send", boom)  # the job uses the module default sender
    job = enqueue("nightly_digest", dedupe_key="digest-fail")
    run_pending()
    db.session.refresh(job)
    assert job.status == "done"
    assert job.result["email_digest"] == "partial" and job.result["pruned_jobs"] == 0


def test_default_smtp_is_blocked_in_tests(app, db):
    _ready(app)
    with pytest.raises(AssertionError, match="real SMTP"):
        real_smtp_send({"to": "a@x.test", "subject": "s", "body": "b"})
