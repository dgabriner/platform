"""Email digest stays off unless the flag and SMTP settings are both present."""
from platform_app.core.jobs import enqueue, run_pending
from platform_app.core.models import Notification
from platform_app.core.notify.digest import digest_mode, pending_messages, run_email_digest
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


def _ready(app):
    app.config["ALERT_EMAIL_DIGEST"] = True
    app.config["ALERT_EMAIL_SMTP_HOST"] = "smtp.test"
    app.config["ALERT_EMAIL_SMTP_PORT"] = 587
    app.config["ALERT_EMAIL_FROM"] = "inbox@test.local"
    app.config["ALERT_EMAIL_SMTP_USER"] = "inbox@test.local"
    app.config["ALERT_EMAIL_SMTP_PASSWORD"] = "secret-not-in-body"
    app.config["ALERT_EMAIL_USE_TLS"] = True


def test_digest_is_off_by_default_and_nightly_result_is_unchanged(app, db):
    assert digest_mode() == "off"
    assert run_email_digest(send=lambda message: (_ for _ in ()).throw(AssertionError("sent"))) is None
    job = enqueue("nightly_digest", dedupe_key="digest-off")
    run_pending()
    db.session.refresh(job)
    assert job.result["pruned_jobs"] == 0
    assert "email_digest" not in job.result


def test_flag_without_smtp_does_not_send(app, db, member):
    app.config["ALERT_EMAIL_DIGEST"] = True
    app.config["ALERT_EMAIL_SMTP_HOST"] = None
    app.config["ALERT_EMAIL_FROM"] = None
    assert digest_mode() == "unconfigured"
    called = []
    out = run_email_digest(send=lambda message: called.append(message))
    assert out["email_digest"] == "skipped" and out["sent"] == 0 and called == []
    app.config["ALERT_EMAIL_SMTP_HOST"] = "smtp.test"
    assert digest_mode() == "unconfigured"  # From is still missing


def test_ready_digest_sends_unread_only_and_hides_the_password(app, db, member):
    _ready(app)
    _FakeSMTP.sent = []
    _FakeSMTP.logins = []
    ws = ensure_default_workspace()
    db.session.add(Notification(workspace_id=ws.id, user_id=member.id, kind="alert", title="Wheat up",
                                body="crossed 8", url="/commodities/3"))
    db.session.commit()
    out = run_email_digest(send=lambda message: _deliver(message))
    assert out == {"email_digest": "sent", "sent": 1, "failed": 0}
    assert len(_FakeSMTP.sent) == 1
    raw = _FakeSMTP.sent[0].as_string()
    assert "Wheat up" in raw and "/commodities/3" in raw
    assert "secret-not-in-body" not in raw
    assert _FakeSMTP.logins == [("inbox@test.local", "secret-not-in-body")]
    read = db.session.execute(db.select(Notification)).scalar_one()
    read.read_at = read.created_at
    db.session.commit()
    _FakeSMTP.sent = []
    assert run_email_digest(send=lambda message: _deliver(message))["sent"] == 0
    assert _FakeSMTP.sent == []


def _deliver(message):
    from platform_app.core.notify.digest import smtp_send
    smtp_send(message, client_factory=_FakeSMTP)


def test_pending_messages_skip_read_rows(app, db, member):
    ws = ensure_default_workspace()
    note = Notification(workspace_id=ws.id, user_id=member.id, kind="alert", title="Old", body="", url="/alerts/")
    note.read_at = utcnow()
    db.session.add(note)
    db.session.commit()
    assert pending_messages() == []


def test_send_failure_is_counted_and_nightly_still_finishes(app, db, member):
    _ready(app)
    ws = ensure_default_workspace()
    db.session.add(Notification(workspace_id=ws.id, user_id=member.id, kind="alert", title="X", body="y"))
    db.session.commit()

    def boom(message):
        raise OSError("connection refused")

    out = run_email_digest(send=boom)
    assert out["sent"] == 0 and out["failed"] == 1 and out["email_digest"] == "partial"
    app.config["ALERT_EMAIL_SMTP_HOST"] = "127.0.0.1"
    app.config["ALERT_EMAIL_SMTP_PORT"] = 1
    job = enqueue("nightly_digest", dedupe_key="digest-fail")
    run_pending()
    db.session.refresh(job)
    assert job.status == "done"
    assert job.result["email_digest"] == "partial" and job.result["pruned_jobs"] == 0
