"""Optional email digest of unread inbox rows.

Off unless ALERT_EMAIL_DIGEST is true and ALERT_EMAIL_SMTP_HOST, ALERT_EMAIL_FROM and
ALERT_EMAIL_BASE_URL are all set. Tests and a default install never open a socket. The
nightly job calls run_email_digest(); a disabled digest returns None so the job result
stays unchanged.

Each message goes to exactly one address. Links in the body are absolute (base URL plus
the inbox path), and dates are shown in DISPLAY_TZ. A notification that was emailed gets
emailed_at, so the next nightly run does not send it again even if it is still unread.
"""
import logging
import smtplib
from email.message import EmailMessage
from email.utils import parseaddr

from flask import current_app

from platform_app.core.extensions import db
from platform_app.core.utils import path_for, to_local, utcnow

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
    if not base_url():
        return "unconfigured"
    return "ready"


def base_url() -> str:
    """ALERT_EMAIL_BASE_URL without a trailing slash, or "" when unset or not http(s)."""
    raw = (current_app.config.get("ALERT_EMAIL_BASE_URL") or "").strip().rstrip("/")
    if not raw.startswith(("https://", "http://")) or any(c in raw for c in " \r\n\t"):
        return ""
    return raw


def single_address(value) -> str | None:
    """The one plain address in ``value``, or None. Refuses lists, names, and header breaks."""
    text = (value or "").strip()
    if not text or any(c in text for c in ",;<>\r\n\t \"'"):
        return None
    name, addr = parseaddr(text)
    if name or addr != text or addr.count("@") != 1:
        return None
    local, _, domain = addr.partition("@")
    if not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
        return None
    return addr


def _absolute(url: str | None, base: str) -> str | None:
    if not url:
        return None
    if url.startswith(("https://", "http://")):
        return url
    if url.startswith("/") and not url.startswith("//"):
        return base + url
    return None


def pending_messages() -> list[dict]:
    """One plain-text message per user and workspace with unread rows not yet emailed. No secrets.

    A user whose email is not a single plain address is skipped (logged), never sent."""
    from platform_app.core.models import Notification, User, Workspace
    base = base_url()
    tz = current_app.config.get("DISPLAY_TZ") or "America/Los_Angeles"
    rows = db.session.execute(
        db.select(Notification, User, Workspace)
        .join(User, User.id == Notification.user_id)
        .join(Workspace, Workspace.id == Notification.workspace_id)
        .where(Notification.read_at.is_(None), Notification.emailed_at.is_(None), User.active.is_(True))
        .order_by(User.id, Notification.workspace_id, Notification.id.desc())
    ).all()
    grouped: dict[tuple, list] = {}
    for note, user, ws in rows:
        grouped.setdefault((user.id, user.email, ws.id, ws.name), []).append(note)
    messages = []
    for (user_id, email, ws_id, ws_name), notes in grouped.items():
        to = single_address(email)
        if to is None:
            log.warning("email digest skipped a user without a single address", extra={"user_id": user_id})
            continue
        shown = notes[:_MAX_LINES]
        lines = [f"You have {len(notes)} unread notification(s) in {ws_name}.", ""]
        for note in shown:
            when = to_local(note.created_at, tz).strftime("%Y-%m-%d %H:%M") if note.created_at else ""
            lines.append(f"- {note.title}" + (f" ({when})" if when else ""))
            if note.body:
                lines.append(f"  {note.body[:300]}")
            link = _absolute(note.url, base)
            if link:
                lines.append(f"  {link}")
        if len(notes) > _MAX_LINES:
            lines.append(f"... and {len(notes) - _MAX_LINES} more")
        lines.append("")
        lines.append(f"Open the inbox: {_absolute(path_for('notify.inbox'), base)}")
        messages.append({
            "user_id": user_id,
            "workspace_id": ws_id,
            "to": to,
            "subject": f"Hello DB: {len(notes)} unread in {ws_name}"[:200],
            "body": "\n".join(lines),
            "notification_ids": [n.id for n in notes],
        })
    return messages


def smtp_send(message: dict, *, client_factory=None) -> None:
    """Send one digest. Caller has already checked digest_mode() == 'ready'."""
    cfg = current_app.config
    msg = EmailMessage()
    msg["Subject"] = message["subject"]
    to = single_address(message.get("to"))
    if to is None:
        raise ValueError("digest To must be exactly one plain address")
    msg["From"] = cfg["ALERT_EMAIL_FROM"]
    msg["To"] = to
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
            continue
        _mark_emailed(message.get("notification_ids") or [])
    return {"email_digest": "sent" if not failed else "partial", "sent": sent, "failed": failed}


def _mark_emailed(ids: list[int]) -> None:
    """Stamp emailed_at right after a send, so a later failure cannot cause a resend."""
    if not ids:
        return
    from platform_app.core.models import Notification
    db.session.execute(db.update(Notification).where(Notification.id.in_(ids), Notification.emailed_at.is_(None))
                       .values(emailed_at=utcnow()))
    db.session.commit()
