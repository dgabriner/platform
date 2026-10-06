"""In-process failed-password limiter for /login and POST /api/v1/auth/token.

Limits are per process (not shared across gunicorn workers). See README.
"""
from __future__ import annotations

import threading
import time

_FAIL_LOCK = threading.Lock()
_FAIL_ATTEMPTS: dict[str, list[float]] = {}

FAIL_LIMIT = 5                 # per IP + email
FAIL_IP_LIMIT = 20             # per IP across emails
FAIL_WINDOW_SECONDS = 300.0    # 5 minutes


def _email_key(ip: str, email: str) -> str:
    return f"email|{ip or '?'}|{(email or '').lower()}"


def _ip_key(ip: str) -> str:
    return f"ip|{ip or '?'}"


def _prune(now: float) -> None:
    """Drop timestamps outside the window; remove empty keys."""
    dead: list[str] = []
    for key, stamps in _FAIL_ATTEMPTS.items():
        kept = [t for t in stamps if now - t < FAIL_WINDOW_SECONDS]
        if kept:
            _FAIL_ATTEMPTS[key] = kept
        else:
            dead.append(key)
    for key in dead:
        _FAIL_ATTEMPTS.pop(key, None)


def is_password_rate_limited(email: str, ip: str | None) -> bool:
    now = time.monotonic()
    ip = ip or "?"
    with _FAIL_LOCK:
        _prune(now)
        email_stamps = _FAIL_ATTEMPTS.get(_email_key(ip, email), [])
        ip_stamps = _FAIL_ATTEMPTS.get(_ip_key(ip), [])
        return len(email_stamps) >= FAIL_LIMIT or len(ip_stamps) >= FAIL_IP_LIMIT


def record_password_failure(email: str, ip: str | None) -> None:
    now = time.monotonic()
    ip = ip or "?"
    with _FAIL_LOCK:
        _prune(now)
        _FAIL_ATTEMPTS.setdefault(_email_key(ip, email), []).append(now)
        _FAIL_ATTEMPTS.setdefault(_ip_key(ip), []).append(now)


def clear_password_failures(email: str, ip: str | None) -> None:
    """Clear the per-email bucket on success; leave the per-IP spray counter."""
    ip = ip or "?"
    with _FAIL_LOCK:
        _FAIL_ATTEMPTS.pop(_email_key(ip, email), None)
        _prune(time.monotonic())


def reset_password_failures() -> None:
    """Test helper: wipe all buckets."""
    with _FAIL_LOCK:
        _FAIL_ATTEMPTS.clear()
