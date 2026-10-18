"""Optional email digest of unread inbox rows.

Off unless ALERT_EMAIL_DIGEST is true and both ALERT_EMAIL_SMTP_HOST and ALERT_EMAIL_FROM
are set. Tests and a default install never open a socket. The nightly job calls
run_email_digest(); a disabled digest returns None so the job result stays unchanged.
"""
import logging
import smtplib
from email.message import EmailMessage

from flask import current_app

from platform_app.core.extensions import db

log = logging.getLogger("platform.notify")

_MAX_LINES = 30


def digest_mode() -> str:
    """off (flag false), unconfigured (flag on, no host or From), or ready."""
    cfg = current_app.config
    if not cfg.get("ALERT_EMAIL_DIGEST"):
        return "off"
    if not (cfg.get("ALERT_EMAIL_SMTP_HOST") or "").strip():
        return "unconfigured"
    if not (cfg.get("ALERT_EMAIL_FROM") or "").strip():
        return "unconfigured"
    return "ready"


def pending_messages() -> list[dict]:
    """One plain-text message per user who has unread notifications. No secrets."""
    from platform_app.core.models import Notification, User, Workspace
    rows = db.session.execute(
        db.select(Notification, User, Workspace)
        .join(User, User.id == Notification.user_id)
        .join(Workspace, Workspace.id == Notification.workspace_id)
        .where(Notification.read_at.is_(None), User.active.is_(True))
        .order_by(User.id, Notification.workspace_id, Notification.id.desc())
    ).all()
    grouped: dict[tuple, list] = {}
    for note, user, ws in rows:
        grouped.setdefault((user.id, user.email, ws.id, ws.name), []).append(note)
    messages = []
    for (user_id, email, ws_id, ws_name), notes in grouped.items():
        shown = notes[:_MAX_LINES]
        lines = [f"You have {len(notes)} unread notification(s) in {ws_name}.", ""]
        for note in shown:
            lines.append(f"- {note.title}")
            if note.body:
                lines.append(f"  {note.body[:300]}")
            if note.url and (note.url.startswith("/") or note.url.startswith("https://")
                             or note.url.startswith("http://")):
                lines.append(f"  {note.url}")
        if len(notes) > _MAX_LINES:
            lines.append(f"... and {len(notes) - _MAX_LINES} more")
        lines.append("")
        lines.append("Open the inbox: /notifications/")
        messages.append({
            "user_id": user_id,
            "workspace_id": ws_id,
            "to": email,
            "subject": f"Hello DB: {len(notes)} unread in {ws_name}"[:200],
            "body": "\n".join(lines),
        })
    return messages


def smtp_send(message: dict, *, client_factory=None) -> None:
    """Send one digest. Caller has already checked digest_mode() == 'ready'."""
    cfg = current_app.config
    msg = EmailMessage()
    msg["Subject"] = message["subject"]
    msg["From"] = cfg["ALERT_EMAIL_FROM"]
    msg["To"] = message["to"]
    msg.set_content(message["body"])
    factory = client_factory or smtplib.SMTP
    port = int(cfg.get("ALERT_EMAIL_SMTP_PORT") or 587)
    with factory(cfg["ALERT_EMAIL_SMTP_HOST"], port, timeout=20) as client:
        if cfg.get("ALERT_EMAIL_USE_TLS", True):
            client.starttls()
        user = cfg.get("ALERT_EMAIL_SMTP_USER")
        password = cfg.get("ALERT_EMAIL_SMTP_PASSWORD")
        if user and password:
            client.login(user, password)
        client.send_message(msg)


def run_email_digest(*, send=None) -> dict | None:
    """Send the digest when configured. None when the flag is off (do not record it).

    A raised send error is counted and does not escape: the nightly job must still finish,
    and a retry must not be the only copy of a message that already went out."""
    mode = digest_mode()
    if mode == "off":
        return None
    if mode != "ready":
        return {"email_digest": "skipped", "reason": "smtp not configured", "sent": 0}
    messages = pending_messages()
    if not messages:
        return {"email_digest": "empty", "sent": 0}
    sender = send or smtp_send
    sent = 0
    failed = 0
    for message in messages:
        try:
            sender(message)
            sent += 1
        except Exception as exc:  # noqa: BLE001  (SMTP failure must not abort the nightly job)
            failed += 1
            log.error("email digest send failed", extra={
                "user_id": message.get("user_id"), "error": type(exc).__name__})
    return {"email_digest": "sent" if not failed else "partial", "sent": sent, "failed": failed}
