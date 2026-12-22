"""Thread-safe sliding-window rate limiter with instant cancellation."""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Callable


class RateLimiter:
    """Enforces an RPM ceiling (default 40 RPM) plus minimum inter-request spacing."""

    def __init__(
        self,
        rpm_limit: int = 40,
        window_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.rpm_limit = max(1, int(rpm_limit))
        self.window_s = float(window_s)
        self._clock = clock
        self._lock = threading.Lock()
        self._timestamps: deque[float] = deque()

    def set_limit(self, rpm_limit: int) -> None:
        with self._lock:
            self.rpm_limit = max(1, int(rpm_limit))

    @property
    def min_interval_s(self) -> float:
        return self.window_s / self.rpm_limit

    def _prune(self, now: float) -> None:
        cutoff = now - self.window_s
        while self._timestamps and self._timestamps[0] <= cutoff:
            self._timestamps.popleft()

    def used(self) -> int:
        with self._lock:
            self._prune(self._clock())
            return len(self._timestamps)

    def acquire(
        self,
        cancel_event: threading.Event | None = None,
        on_wait: Callable[[float], None] | None = None,
    ) -> bool:
        """Reserve one request slot. Returns False if cancelled while waiting."""
        while True:
            if cancel_event and cancel_event.is_set():
                return False
            with self._lock:
                now = self._clock()
                self._prune(now)
                wait_s = 0.0
                if len(self._timestamps) >= self.rpm_limit:
                    wait_s = max(wait_s, (self._timestamps[0] + self.window_s) - now)
                if self._timestamps:
                    elapsed = now - self._timestamps[-1]
                    if elapsed < self.min_interval_s:
                        wait_s = max(wait_s, self.min_interval_s - elapsed)
                if wait_s <= 0.001:
                    self._timestamps.append(now)
                    return True
            if on_wait:
                on_wait(wait_s)
            sleep_for = min(wait_s, 0.25)
            if cancel_event:
                if cancel_event.wait(sleep_for):
                    return False
            else:
                time.sleep(sleep_for)
