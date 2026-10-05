"""Observability helpers (expanded in step 9)."""
import logging

log = logging.getLogger("app.alerts")


def alert(title: str, details: dict | None = None) -> None:
    log.error("ALERT: %s", title, extra={"details": details or {}})
