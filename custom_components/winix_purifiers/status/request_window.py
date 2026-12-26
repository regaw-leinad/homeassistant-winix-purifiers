"""Counts requests so no more than a limit are made in any stretch of time."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable


class RequestWindow:
    def __init__(self, limit: int, window: float, now: Callable[[], float]) -> None:
        self._limit = limit
        self._window = window
        self._now = now
        self._sent_at: deque[float] = deque()

    def record(self) -> None:
        self._sent_at.append(self._now())

    def wait(self) -> float:
        """Seconds until another request fits. 0 when one fits now."""
        if self._limit <= 0:
            return math.inf
        now = self._now()
        while self._sent_at and self._sent_at[0] <= now - self._window:
            self._sent_at.popleft()
        if len(self._sent_at) < self._limit:
            return 0
        return self._sent_at[-self._limit] + self._window - now
