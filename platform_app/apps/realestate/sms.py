"""SMS-shaped stub for Real Estate new-match alerts (C7). Nothing is sent.

Report section 8 wants a new-match alert to reach SMS within one refresh cycle. Outbound
sends are tier 3 (Danny's go-ahead, a Twilio account, a verified number), so this module only
renders the text a text message would carry (at most 160 characters, one GSM segment) and logs
it. `notify_pending_changes` calls it for every delivered `area_match`, in the same job run that
writes the inbox notifications, and the job result keeps the rendered texts. A real channel
would replace `send_sms_stub` and nothing else.
"""
import logging

log = logging.getLogger("platform.apps.realestate.sms")
SMS_MAX_CHARS = 160
PREFIX = "Real Estate: "


def sms_text(title: str, body: str) -> str:
    """One-segment text: prefix, title and body, cut to SMS_MAX_CHARS with an ellipsis."""
    text = " ".join(f"{PREFIX}{title}. {body}".split())
    return text if len(text) <= SMS_MAX_CHARS else text[: SMS_MAX_CHARS - 3].rstrip() + "..."


def send_sms_stub(text: str, *, change_id: int | None = None) -> dict:
    """Log the text instead of sending it. Returns what a sender would report."""
    log.info("sms stub (not sent)", extra={"change_id": change_id, "chars": len(text)})
    return {"change_id": change_id, "body": text, "chars": len(text), "delivered": False, "mode": "stub"}
