"""Whether status is arriving live or by polling, for the log and the sensor."""

from __future__ import annotations

import logging
from collections.abc import Callable

_LOGGER = logging.getLogger(__name__)

LIVE = "live"
POLLING = "polling"


class UpdateMode:
    def __init__(self, poll_seconds: int, current: str | None = None) -> None:
        self._poll_seconds = poll_seconds
        self.current = current
        self._listeners: list[Callable[[], None]] = []

    def listen(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def changed(self, mode: str | None) -> None:
        # Nothing is in use while live updates reconnect. The last mode stands until one is.
        if mode is None or mode == self.current:
            return
        previous, self.current = self.current, mode
        if mode == POLLING:
            _LOGGER.warning(
                "Live updates from Winix are not available, so each purifier is checked "
                "every %d seconds until they return",
                self._poll_seconds,
            )
        elif previous == POLLING:
            _LOGGER.info("Live updates from Winix are back")
        for listener in list(self._listeners):
            listener()
