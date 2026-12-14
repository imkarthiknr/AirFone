"""A small in-memory sliding-window rate limiter for sign-in endpoints.

It counts events per (bucket, key), usually per client IP address. It lives in the app
process, which fits AirFone's one-container hosting; several instances would each keep their
own counts, so a shared store such as Redis would be the next step there.
"""

import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self) -> None:
        self._events: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _trim(self, events: deque[float], window: float, now: float) -> None:
        while events and events[0] <= now - window:
            events.popleft()

    def retry_after(self, bucket: str, key: str, limit: int, window_seconds: float) -> int:
        """Seconds until another event is allowed, or 0 if it is allowed now."""
        if limit <= 0:
            return 0
        now = time.monotonic()
        with self._lock:
            events = self._events.get((bucket, key))
            if not events:
                return 0
            self._trim(events, window_seconds, now)
            if len(events) < limit:
                return 0
            return max(1, int(events[0] + window_seconds - now) + 1)

    def hit(self, bucket: str, key: str) -> None:
        with self._lock:
            self._events[(bucket, key)].append(time.monotonic())
            if len(self._events) > 50_000:  # don't grow without bound under a flood
                self._events.clear()

    def reset(self, bucket: str, key: str) -> None:
        with self._lock:
            self._events.pop((bucket, key), None)
