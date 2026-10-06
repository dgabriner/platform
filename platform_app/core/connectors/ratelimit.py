"""In-process rate limiting for connectors (sliding window, thread-safe).

Each process (web worker, `flask worker`, CLI) keeps its own window, so the real ceiling is
N times the limit with N processes. Limits are set below the vendors' published ones to leave
room; a shared Postgres-backed budget is a later step (see docs/data.md).
"""
import threading
import time
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class RateLimit:
    max_calls: int
    per_seconds: float

    def __str__(self):
        return f"{self.max_calls} per {self.per_seconds:g}s"


class RateLimiter:
    def __init__(self, limit: RateLimit, clock=time.monotonic, sleep=time.sleep):
        self.limit = limit
        self.clock = clock
        self.sleep = sleep
        self._calls: deque = deque()
        self._lock = threading.Lock()

    def acquire(self) -> float:
        """Block until a call is allowed; returns the seconds waited."""
        waited = 0.0
        while True:
            with self._lock:
                now = self.clock()
                while self._calls and now - self._calls[0] >= self.limit.per_seconds:
                    self._calls.popleft()
                if len(self._calls) < self.limit.max_calls:
                    self._calls.append(now)
                    return waited
                delay = self.limit.per_seconds - (now - self._calls[0])
            self.sleep(delay)
            waited += delay


_LIMITERS: dict = {}
_LIMITERS_LOCK = threading.Lock()


def limiter_for(name: str, limit: RateLimit) -> RateLimiter:
    """One shared limiter per connector name in this process."""
    with _LIMITERS_LOCK:
        lim = _LIMITERS.get(name)
        if lim is None or lim.limit != limit:
            lim = _LIMITERS[name] = RateLimiter(limit)
        return lim
